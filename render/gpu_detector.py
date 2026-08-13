"""
render/gpu_detector.py
--------------------------
Detects which Cycles GPU compute backends (CUDA / OPTIX / HIP / ONEAPI /
METAL) a given Blender installation can actually see devices for, and
resolves a job's requested device preference ("CPU" / "GPU" / a specific
backend) down to a concrete, valid Cycles compute_device_type.

This is also the "Prefer GPU Rendering" auto-detection/auto-selection
logic: NVIDIA -> OPTIX (preferred) or CUDA, AMD -> HIP, Intel -> ONEAPI,
Apple -> METAL. See _DEVICE_TYPE_CANDIDATES below for the exact
preference order used when the caller just asks for generic "GPU".

Why this exists:
    Blender's `compute_device_type` preference only accepts NONE, CUDA,
    OPTIX, HIP, ONEAPI, or METAL. The old code passed the user-facing "GPU" value
    straight into that preference, which is not a valid value - Blender
    silently ignored it (caught by a broad except in the generated
    script) and rendering fell back to whatever device Blender's user
    preferences already happened to have configured. That's the root
    cause of "GPU rendering in background mode is unreliable."

    This module asks Blender itself, via a short background invocation,
    which backends have at least one enumerable device on this machine,
    caches the answer per Blender executable, and picks the best
    available match - falling back to CPU (and telling the caller why)
    when nothing usable is found.

This module is Qt-based (uses QProcess + a nested QEventLoop) but does
not touch any widgets, so it stays safe to call from non-UI code such as
render_engine.py.
"""

import json
import os
import tempfile
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QEventLoop, QProcess, QTimer

from utils.logger import get_logger

log = get_logger("gpu_detector")

# Preference order when the user asks for generic "GPU" rather than a
# specific backend: prefer OptiX (fastest on RTX cards), then CUDA
# (broadest NVIDIA support), then HIP (AMD), then oneAPI (Intel), then
# Metal (Apple - included for completeness even though this app targets
# Windows). This order is also what "best available GPU" means for the
# purposes of automatic vendor/backend selection: whichever of these a
# machine actually has usable devices for, in this priority order, wins.
_DEVICE_TYPE_CANDIDATES = ["OPTIX", "CUDA", "HIP", "ONEAPI", "METAL"]

_MARKER = "TRZX_GPU_DEVICES:"

_DETECT_SCRIPT = f"""
import bpy
import json

result = {{}}
try:
    prefs = bpy.context.preferences.addons['cycles'].preferences
    for device_type in {_DEVICE_TYPE_CANDIDATES!r}:
        try:
            prefs.compute_device_type = device_type
            prefs.get_devices()
            names = [d.name for d in prefs.devices if d.type == device_type]
            if names:
                result[device_type] = names
        except Exception:
            continue
except Exception as e:
    print(f"[TRZX] GPU detection failed: {{e}}")

print({_MARKER!r} + json.dumps(result))
"""

# Per-process cache: {normalized_blender_exe_path: {device_type: [names]}}
_DETECTION_CACHE: Dict[str, Dict[str, List[str]]] = {}


def _write_detect_script() -> str:
    tmp_dir = os.path.join(tempfile.gettempdir(), "trzx_render_queue")
    os.makedirs(tmp_dir, exist_ok=True)
    script_path = os.path.join(tmp_dir, "gpu_detect.py")
    with open(script_path, "w", encoding="utf-8") as f:
        f.write(_DETECT_SCRIPT)
    return script_path


def detect_gpu_devices(blender_exe: str, timeout_ms: int = 45000, force: bool = False) -> Dict[str, List[str]]:
    """
    Asks the given Blender executable which Cycles GPU backends have at
    least one usable device on this machine.

    Returns a dict like {"OPTIX": ["NVIDIA GeForce RTX 4070"], "CUDA": [...]}.
    An empty dict means no GPU compute devices were found (or detection
    failed / timed out) - callers should treat that as "CPU only".

    Results are cached per executable for the lifetime of the app process
    since the hardware/driver situation doesn't change mid-session. Pass
    force=True to bypass the cache (e.g. a manual "Re-scan GPUs" action).

    timeout_ms defaults to 45s rather than a shorter value because the
    very first CUDA/OptiX call after a fresh driver install - or on a
    newly released GPU architecture the installed Blender build has no
    precompiled kernels for yet (e.g. RTX 50-series/Blackwell cards on
    older Blender/driver combinations) - can take much longer than a
    typical warm enumeration. A too-short timeout here doesn't just delay
    startup; it silently misclassifies a real GPU as "not found," which
    then causes every job to fall back to CPU with no clear explanation.

    Runs the detection Blender process through a nested Qt event loop
    rather than a blocking subprocess.run(), so the UI keeps painting and
    processing events while it waits (typically a couple of seconds).
    """
    key = os.path.normcase(os.path.normpath(blender_exe)) if blender_exe else ""
    if not force and key in _DETECTION_CACHE:
        return _DETECTION_CACHE[key]

    if not blender_exe or not os.path.isfile(blender_exe):
        _DETECTION_CACHE[key] = {}
        return {}

    script_path = _write_detect_script()
    process = QProcess()
    process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
    if os.name == "nt":
        try:
            def _hide_console(args):
                args.flags |= 0x08000000  # CREATE_NO_WINDOW
            process.setCreateProcessArgumentsModifier(_hide_console)
        except Exception:
            pass  # Best-effort only; a stray console window is cosmetic.

    args = ["-b", "--factory-startup", "--python", script_path]
    process.start(blender_exe, args)

    if not process.waitForStarted(5000):
        log.warning(f"GPU detection process failed to start for {blender_exe}")
        _DETECTION_CACHE[key] = {}
        _cleanup(script_path)
        return {}

    loop = QEventLoop()
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(loop.quit)
    process.finished.connect(loop.quit)
    timer.start(timeout_ms)
    loop.exec()

    timed_out = process.state() != QProcess.ProcessState.NotRunning
    if timed_out:
        log.warning(
            f"GPU detection timed out for {blender_exe} after {timeout_ms}ms; "
            "killing detector process. This does NOT necessarily mean there is "
            "no GPU - it can also mean this system's driver/GPU combination is "
            "just slow to enumerate devices for the first time."
        )
        process.kill()
        process.waitForFinished(2000)

    output = bytes(process.readAllStandardOutput()).decode("utf-8", errors="replace")
    result: Dict[str, List[str]] = {}
    marker_found = False
    for line in output.splitlines():
        if line.startswith(_MARKER):
            marker_found = True
            try:
                result = json.loads(line[len(_MARKER):])
            except Exception as exc:
                log.warning(f"Could not parse GPU detection output: {exc}")

    _cleanup(script_path)
    _DETECTION_CACHE[key] = result
    if timed_out and not marker_found:
        log.info(f"GPU detection for {blender_exe}: timed out before reporting - treating as no GPU for this session.")
    else:
        log.info(f"GPU detection for {blender_exe}: {result or 'no GPU devices found (Blender reported no enumerable devices)'}")
    return result


def _cleanup(script_path: str):
    try:
        if os.path.exists(script_path):
            os.remove(script_path)
    except Exception:
        pass


def resolve_effective_device(blender_exe: str, requested_device: str) -> Tuple[str, Optional[str]]:
    """
    Resolves a job's requested device preference to a concrete, valid
    Cycles compute_device_type, based on what's actually available on
    this machine for this Blender install.

    Returns (effective_device, fallback_message). fallback_message is
    None when the requested device was honored as-is; otherwise it's a
    human-readable string explaining why CPU rendering was used instead
    (suitable for the live console / job log).
    """
    if requested_device == "CPU":
        return "CPU", None

    devices = detect_gpu_devices(blender_exe)

    if requested_device == "GPU":
        for candidate in _DEVICE_TYPE_CANDIDATES:
            if devices.get(candidate):
                return candidate, None
        return "CPU", ("[TRZX] No compatible GPU render device was detected for this "
                        "Blender install - falling back to CPU rendering.")

    if requested_device in _DEVICE_TYPE_CANDIDATES:
        if devices.get(requested_device):
            return requested_device, None
        return "CPU", (f"[TRZX] Requested device '{requested_device}' has no usable devices "
                        f"on this system - falling back to CPU rendering.")

    # Unknown device string - be safe rather than silently misconfigure.
    return "CPU", f"[TRZX] Unrecognized device setting '{requested_device}' - using CPU."


def clear_cache():
    """Forces the next detect_gpu_devices() call to re-probe hardware."""
    _DETECTION_CACHE.clear()
