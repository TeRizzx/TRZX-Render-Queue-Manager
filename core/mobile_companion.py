"""
core/mobile_companion.py
-------------------------
Backend for the "Mobile Companion" feature: lets the read-only TRZX
Companion mobile app watch this desktop app's render queue over the
local network.

This module owns three things:

    PairingManager   - generates/validates 6-digit connection codes and
                        keeps the list of paired devices (persisted to
                        settings/mobile_devices.json so a phone stays
                        paired across app restarts).

    CompanionServer   - a small asyncio WebSocket server
                        (RFC6455, via the `websockets` package) run on
                        a background thread. Broadcasts queue snapshots,
                        frame previews, and notifications to every
                        paired, connected device. Never accepts any
                        message from a client that would control the
                        queue - this is enforced by only ever reading
                        `type` values from a fixed allow-list of
                        read-only handshake/keepalive messages.

    build_snapshot()  - turns live QueueManager / SystemMonitor /
                        Blender installation state into the plain-dict
                        JSON payload the mobile app understands.

The desktop UI (ui/dialogs/mobile_companion_dialog.py, ui/main_window.py)
only ever talks to CompanionServer/PairingManager through Qt signals and
plain method calls - none of this file imports Qt widgets, so it stays
testable and reusable headless.
"""

import asyncio
import json
import os
import secrets
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from PySide6.QtCore import QObject, Signal

from core.app_config import APP_VERSION, SETTINGS_DIR
from utils.logger import get_logger

log = get_logger("mobile_companion")

DEVICES_FILE = os.path.join(SETTINGS_DIR, "mobile_devices.json")

CODE_TTL_SECONDS = 5 * 60          # connection codes expire after 5 minutes unused
PING_INTERVAL_SECONDS = 20
DEFAULT_PORT = 8765
PREVIEW_MAX_DIM = 480               # long edge, px - "resized preview", never full-res

# Messages a client is allowed to send. Anything else is ignored - the
# mobile app has no queue-control vocabulary at all, so this list can
# never grow controls in by accident.
_ALLOWED_CLIENT_TYPES = {"pair", "resume", "ping"}


# ---------------------------------------------------------------------------
# Pairing
# ---------------------------------------------------------------------------

@dataclass
class PairedDevice:
    device_id: str
    token: str
    name: str
    paired_at: float
    last_seen: float
    connected: bool = False

    def to_dict(self) -> dict:
        return {
            "device_id": self.device_id,
            "token": self.token,
            "name": self.name,
            "paired_at": self.paired_at,
            "last_seen": self.last_seen,
        }

    @staticmethod
    def from_dict(d: dict) -> "PairedDevice":
        return PairedDevice(
            device_id=d["device_id"],
            token=d["token"],
            name=d.get("name", "Mobile Device"),
            paired_at=d.get("paired_at", time.time()),
            last_seen=d.get("last_seen", time.time()),
        )


class PairingManager:
    """
    Thread-safe. Owns the active connection code and the persisted list
    of paired devices. Called both from the Qt main thread (dialog
    actions) and the asyncio server thread (validating incoming pair
    requests), so every public method takes a lock.
    """

    def __init__(self, path: str = DEVICES_FILE):
        self._path = path
        self._lock = threading.Lock()
        self._active_code: Optional[str] = None
        self._code_expires_at: float = 0.0
        self._devices: Dict[str, PairedDevice] = {}
        self._load()

    # -- persistence ---------------------------------------------------
    def _load(self):
        if os.path.exists(self._path):
            try:
                with open(self._path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                for d in raw.get("devices", []):
                    dev = PairedDevice.from_dict(d)
                    self._devices[dev.token] = dev
            except Exception as exc:
                log.warning(f"Failed to load paired devices: {exc}")

    def _save(self):
        try:
            with open(self._path, "w", encoding="utf-8") as f:
                json.dump({"devices": [d.to_dict() for d in self._devices.values()]}, f, indent=2)
        except Exception as exc:
            log.error(f"Failed to save paired devices: {exc}")

    # -- connection codes ------------------------------------------------
    def generate_code(self) -> str:
        """Generates a new 6-digit code, invalidating any previous unused code."""
        with self._lock:
            code = f"{secrets.randbelow(1_000_000):06d}"
            self._active_code = code
            self._code_expires_at = time.time() + CODE_TTL_SECONDS
            return code

    def clear_code(self):
        with self._lock:
            self._active_code = None
            self._code_expires_at = 0.0

    def code_status(self) -> Optional[dict]:
        """Returns {'code': ..., 'seconds_left': ...} or None if no active code."""
        with self._lock:
            if not self._active_code:
                return None
            remaining = self._code_expires_at - time.time()
            if remaining <= 0:
                self._active_code = None
                return None
            return {"code": self._active_code, "seconds_left": int(remaining)}

    def try_pair(self, code: str, device_name: str) -> Optional[PairedDevice]:
        """Validates a submitted code and, on success, mints a new paired device."""
        with self._lock:
            if not self._active_code or code != self._active_code:
                return None
            if time.time() > self._code_expires_at:
                self._active_code = None
                return None
            # Code is single-use: consume it immediately on success.
            self._active_code = None
            self._code_expires_at = 0.0

            device = PairedDevice(
                device_id=str(uuid.uuid4()),
                token=secrets.token_urlsafe(32),
                name=device_name or "Mobile Device",
                paired_at=time.time(),
                last_seen=time.time(),
            )
            self._devices[device.token] = device
            self._save()
            return device

    def resume(self, token: str) -> Optional[PairedDevice]:
        with self._lock:
            device = self._devices.get(token)
            if device is None:
                return None
            device.last_seen = time.time()
            self._save()
            return device

    def mark_seen(self, token: str, connected: bool):
        with self._lock:
            device = self._devices.get(token)
            if device:
                device.last_seen = time.time()
                device.connected = connected

    def disconnect_device(self, device_id: str):
        """Revokes a paired device's token; it must re-pair with a fresh code."""
        with self._lock:
            token = next((t for t, d in self._devices.items() if d.device_id == device_id), None)
            if token:
                del self._devices[token]
                self._save()
        return token  # caller (server) uses this to drop any live socket

    def list_devices(self) -> List[PairedDevice]:
        with self._lock:
            return list(self._devices.values())


# ---------------------------------------------------------------------------
# Snapshot builder - turns live app state into the wire payload
# ---------------------------------------------------------------------------

def build_snapshot(queue_manager, blender_installations, system_stats=None) -> dict:
    """
    Builds the read-only JSON snapshot sent to paired mobile devices.
    Pulls only display data (never file paths beyond a basename, never
    anything a control surface would need) from the live QueueManager.
    """
    from queue.render_job import JobStatus  # local import avoids a cycle at module load

    jobs = queue_manager.jobs
    active = next((j for j in jobs if j.status == JobStatus.RENDERING), None)
    queued_or_active = [j for j in jobs if j.status in (JobStatus.QUEUED, JobStatus.RENDERING)]

    if active:
        overall_status = "Paused" if queue_manager.is_paused else "Rendering"
    elif queued_or_active:
        overall_status = "Idle"
    elif jobs and all(j.status == JobStatus.COMPLETED for j in jobs):
        overall_status = "Completed"
    elif any(j.status == JobStatus.FAILED for j in jobs):
        overall_status = "Failed"
    else:
        overall_status = "Idle"

    default_install = next((i for i in blender_installations if i.is_default), None)
    blender_version = default_install.version if default_install else (
        blender_installations[0].version if blender_installations else "Unknown"
    )

    position = None
    total = len(jobs)
    if active:
        position = jobs.index(active) + 1

    def job_payload(j) -> dict:
        return {
            "job_id": j.job_id,
            "file_name": j.file_name,
            "status": j.status.value,
            "current_frame": j.current_frame,
            "total_frames": j.total_frames,
            "progress_percent": round(j.progress_percent, 1),
            "eta_seconds": j.eta_seconds,
            "elapsed_seconds": j.elapsed_seconds,
            "blender_version": j.blender_version,
            "error_message": j.error_message,
        }

    device_type = "GPU"
    if active is not None:
        device_type = "CPU" if getattr(active.settings, "device", "GPU") == "CPU" else "GPU"
    elif system_stats is not None and system_stats.gpu_name is None:
        device_type = "CPU"

    return {
        "app_version": APP_VERSION,
        "server_time": time.time(),
        "connection_status": "connected",
        "queue_status": overall_status,
        "queue_position": {"current": position, "total": total} if position else None,
        "current_job": job_payload(active) if active else None,
        "render_device": device_type,
        "blender_version": blender_version,
        "queue": [job_payload(j) for j in jobs],
        "counts": {
            "queued": sum(1 for j in jobs if j.status == JobStatus.QUEUED),
            "rendering": sum(1 for j in jobs if j.status == JobStatus.RENDERING),
            "completed": sum(1 for j in jobs if j.status == JobStatus.COMPLETED),
            "failed": sum(1 for j in jobs if j.status == JobStatus.FAILED),
        },
    }


def build_preview_thumbnail(image_path: str) -> Optional[str]:
    """
    Resizes a rendered frame down to a small base64 JPEG suitable for the
    mobile preview cards. Returns None (never raises) if Pillow isn't
    available or the file can't be read - the desktop app keeps working
    either way, previews just won't show up on mobile.
    """
    try:
        from PIL import Image
        import io
        import base64

        with Image.open(image_path) as img:
            img = img.convert("RGB")
            w, h = img.size
            scale = PREVIEW_MAX_DIM / max(w, h)
            if scale < 1.0:
                img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=78)
            return base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception as exc:
        log.debug(f"Preview thumbnail generation skipped for {image_path}: {exc}")
        return None


# ---------------------------------------------------------------------------
# WebSocket server
# ---------------------------------------------------------------------------

class CompanionServer(QObject):
    """
    Runs a websockets server on a dedicated background thread with its
    own asyncio event loop. All Qt-visible state changes (device
    connected/disconnected) are emitted as signals; broadcasting a
    snapshot from the Qt main thread is done via `broadcast()`, which
    safely hops onto the asyncio loop.
    """

    device_connected = Signal(str)      # device_id
    device_disconnected = Signal(str)   # device_id
    server_error = Signal(str)

    def __init__(self, pairing: PairingManager, port: int = DEFAULT_PORT, parent=None):
        super().__init__(parent)
        self.pairing = pairing
        self.port = port
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._server = None
        self._clients: Dict[str, object] = {}   # device_id -> websocket connection
        self._running = False

    # -- lifecycle -------------------------------------------------------
    def start(self):
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._run_loop, daemon=True, name="TRZXCompanionServer")
        self._thread.start()

    def stop(self):
        self._running = False
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(self._shutdown(), self._loop)
        if self._thread:
            self._thread.join(timeout=3)

    async def _shutdown(self):
        if self._server:
            self._server.close()
            await self._server.wait_closed()
        self._loop.stop()

    def _run_loop(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._serve())
            self._loop.run_forever()
        except Exception as exc:
            log.error(f"Companion server failed: {exc}")
            self.server_error.emit(str(exc))
        finally:
            self._loop.close()

    async def _serve(self):
        try:
            import websockets
        except ImportError:
            log.error("The 'websockets' package is required for Mobile Companion. "
                       "Install it with: pip install websockets")
            self.server_error.emit("The 'websockets' package is not installed.")
            return

        self._server = await websockets.serve(self._handle_client, "0.0.0.0", self.port)
        log.info(f"Mobile Companion server listening on port {self.port}")

    # -- client handling ---------------------------------------------------
    async def _handle_client(self, websocket):
        device_id = None
        try:
            device_id = await self._handshake(websocket)
            if device_id is None:
                return

            self._clients[device_id] = websocket
            self.pairing.mark_seen(self._token_for(device_id), connected=True)
            self.device_connected.emit(device_id)

            async for raw in websocket:
                try:
                    msg = json.loads(raw)
                except Exception:
                    continue
                if msg.get("type") not in _ALLOWED_CLIENT_TYPES:
                    continue  # read-only companion: silently ignore anything else
                if msg.get("type") == "ping":
                    await websocket.send(json.dumps({"type": "pong"}))
        except Exception as exc:
            log.debug(f"Companion client connection ended: {exc}")
        finally:
            if device_id:
                self._clients.pop(device_id, None)
                token = self._token_for(device_id)
                if token:
                    self.pairing.mark_seen(token, connected=False)
                self.device_disconnected.emit(device_id)

    def _token_for(self, device_id: str) -> Optional[str]:
        for d in self.pairing.list_devices():
            if d.device_id == device_id:
                return d.token
        return None

    async def _handshake(self, websocket) -> Optional[str]:
        try:
            raw = await asyncio.wait_for(websocket.recv(), timeout=15)
        except Exception:
            return None
        try:
            msg = json.loads(raw)
        except Exception:
            return None

        msg_type = msg.get("type")
        if msg_type not in _ALLOWED_CLIENT_TYPES:
            await websocket.send(json.dumps({"type": "pair_error", "reason": "unsupported_request"}))
            return None

        if msg_type == "pair":
            device = self.pairing.try_pair(str(msg.get("code", "")).strip(), msg.get("device_name", ""))
            if device is None:
                await websocket.send(json.dumps({"type": "pair_error", "reason": "invalid_or_expired_code"}))
                return None
            await websocket.send(json.dumps({
                "type": "pair_ok", "token": device.token, "device_id": device.device_id,
            }))
            return device.device_id

        if msg_type == "resume":
            device = self.pairing.resume(str(msg.get("token", "")))
            if device is None:
                await websocket.send(json.dumps({"type": "resume_error", "reason": "not_paired"}))
                return None
            await websocket.send(json.dumps({"type": "resume_ok", "device_id": device.device_id}))
            return device.device_id

        return None

    # -- outbound broadcasts ------------------------------------------------
    def broadcast(self, payload: dict):
        if not self._loop or not self._running:
            return
        asyncio.run_coroutine_threadsafe(self._broadcast_coro(payload), self._loop)

    async def _broadcast_coro(self, payload: dict):
        if not self._clients:
            return
        data = json.dumps(payload)
        dead = []
        for device_id, ws in list(self._clients.items()):
            try:
                await ws.send(data)
            except Exception:
                dead.append(device_id)
        for device_id in dead:
            self._clients.pop(device_id, None)

    def disconnect_device_now(self, device_id: str):
        """Forcibly drops a live connection (used when the user hits Disconnect)."""
        ws = self._clients.get(device_id)
        if ws and self._loop:
            asyncio.run_coroutine_threadsafe(ws.close(), self._loop)

    @property
    def connected_device_ids(self) -> List[str]:
        return list(self._clients.keys())
