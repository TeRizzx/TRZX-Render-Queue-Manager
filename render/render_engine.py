"""
render/render_engine.py
--------------------------
Wraps the Blender command-line interface in a Qt-native worker built on
QProcess. Streams stdout live (progress / frame lines / errors), parses
render progress out of Blender's console output, and exposes Qt signals
the UI consumes for the live console, progress bars, and ETA calculation.

Why QProcess instead of QThread + subprocess.Popen:
    The previous implementation ran subprocess.Popen inside a QThread and
    blocked that thread reading Blender's stdout line-by-line. QThread
    objects must not be destroyed while their underlying OS thread is
    still alive; because `run()` didn't return until well after the
    "finished" signals were emitted (it still had cleanup + `wait()` to
    do), the queue manager could drop its last Python reference to the
    worker while the thread was technically still finishing up. Once
    garbage collected, Qt printed "QThread: Destroyed while thread ...
    is still running" and, depending on timing, took the app down with
    it - always right as Blender kept rendering in the background,
    matching the reported crash.

    QProcess runs the child process asynchronously through Qt's own
    event loop - no worker thread, no `run()` to babysit, nothing to
    destroy mid-flight. This class is a plain QObject; all of its work
    happens via signals (readyReadStandardOutput / finished /
    errorOccurred) delivered on the main thread, exactly like every
    other Qt object in this app.

This module never touches Qt widgets directly - only signals - so it
stays cleanly testable and reusable outside the GUI if needed.
"""

import json
import os
import re
import time
from typing import Dict, Optional

from PySide6.QtCore import QObject, QProcess, QTimer, Signal

from core.blender_detector import query_blender_version
from core.settings_manager import settings
from render.gpu_detector import resolve_effective_device
from render.render_settings import RenderSettings
from render.script_builder import DEBUG_MARKER, write_driver_script
from utils.logger import get_logger

log = get_logger("render_engine")

# Blender prints lines like: "Fra:12 Mem:120.5M (Peak 200.1M) | Time:00:03.21 | ..."
FRAME_LINE_RE = re.compile(r"Fra:(\d+)")
SAMPLE_LINE_RE = re.compile(r"Sample\s+(\d+)\s*/\s*(\d+)")
SAVED_LINE_RE = re.compile(r"Saved:\s*'(.+?)'")

# query_blender_version() spawns a Blender process (~1-2s). Cache per
# executable for the lifetime of the app process so every job in a
# queue doesn't re-pay that cost.
_VERSION_CACHE: Dict[str, str] = {}


def _cached_blender_version(blender_exe: str) -> str:
    key = os.path.normcase(os.path.normpath(blender_exe)) if blender_exe else ""
    if key not in _VERSION_CACHE:
        _VERSION_CACHE[key] = query_blender_version(blender_exe) or "Unknown"
    return _VERSION_CACHE[key]

# How long to wait after a polite terminate() before force-killing a
# render process that isn't responding (stop / skip / app shutdown).
_TERMINATE_GRACE_MS = 4000

# How long we'll go without ANY new stdout line before telling the user
# this is likely GPU kernel compilation, not a hang.
#
# Newer NVIDIA architectures (e.g. RTX 50-series / Blackwell) are not
# guaranteed to have precompiled CUDA/OptiX kernels bundled with a given
# Blender build. The first Cycles GPU render on such a card can spend
# several minutes silently JIT-compiling kernels before anything else
# happens - Blender prints nothing to stdout during this phase. Without
# this watchdog, the UI just shows "starting..." indefinitely and looks
# identical to a real hang, which is exactly the confusing symptom
# reported on RTX 5060 systems. This does not change render behavior at
# all - it only surfaces an explanatory message if the silence runs long.
_STALL_WARNING_MS = 30000


class RenderWorker(QObject):
    """
    Runs a single Blender render job as a QProcess and emits progress.

    Signals:
        log_line(str)                 - raw stdout/stderr line for the console
        frame_progress(int, int)      - (current_frame, total_frames)
        sample_progress(int, int)     - (current_sample, total_samples) if available
        frame_saved(str)              - path of an output file that was written
        finished_ok(str)              - job_id, render completed successfully
        finished_error(str, str)      - job_id, error message
        started_job(str)              - job_id
        device_fallback(str, str)     - job_id, human-readable reason CPU was used
    """

    log_line = Signal(str)
    frame_progress = Signal(int, int)
    sample_progress = Signal(int, int)
    frame_saved = Signal(str)
    finished_ok = Signal(str)
    finished_error = Signal(str, str)
    started_job = Signal(str)
    device_fallback = Signal(str, str)

    def __init__(self, job_id: str, blend_file: str, blender_exe: str,
                 settings: RenderSettings, output_path: str, parent=None):
        super().__init__(parent)
        self.job_id = job_id
        self.blend_file = blend_file
        self.blender_exe = blender_exe
        self.settings = settings
        self.output_path = output_path

        self._process: Optional[QProcess] = None
        self._script_path: Optional[str] = None
        self._stdout_buffer = ""
        self._paused = False
        self._stop_requested = False
        self._skip_requested = False
        self._finished_emitted = False
        self.start_time: Optional[float] = None
        self.total_frames = 1

        # Stall watchdog - see _STALL_WARNING_MS comment above.
        self._stall_timer = QTimer(self)
        self._stall_timer.setSingleShot(True)
        self._stall_timer.timeout.connect(self._on_stall_warning)
        self._stall_warned = False

    # ------------------------------------------------------------------
    # Entry point (replaces QThread.start()/run())
    # ------------------------------------------------------------------
    def start(self):
        self.started_job.emit(self.job_id)
        self.start_time = time.time()

        if not os.path.isfile(self.blender_exe):
            self._fail(f"Blender executable not found: {self.blender_exe}")
            return
        if not os.path.isfile(self.blend_file):
            self._fail(f"Blend file not found: {self.blend_file}")
            return

        blender_version = _cached_blender_version(self.blender_exe)
        self.log_line.emit(f"[TRZX] Blender executable: {self.blender_exe}")
        self.log_line.emit(f"[TRZX] Blender version: {blender_version}")

        self.log_line.emit("[TRZX] Detecting available render devices...")
        # IMPORTANT: resolved the same way regardless of render mode.
        #
        # "Use Blend File Render Settings" mode never overrides the job's
        # own settings.device (that field isn't even relevant there) - but
        # it still needs to know what GPU hardware is actually available
        # on this machine, because --factory-startup wipes Blender's own
        # enabled-device preferences before every render (see
        # script_builder.py's module docstring for the full explanation).
        # Without restoring that, a .blend file saved with
        # scene.cycles.device == 'GPU' would silently render on CPU every
        # single time - which was the root cause of "renders on GPU in
        # Blender directly, but CPU through TRZX."
        #
        # So we always resolve against a generic "GPU" request here. In
        # "Global Render Settings" mode this doubles as the actual device
        # choice (identical to what settings.device == 'GPU' would have
        # resolved to); an explicit CPU or specific-backend choice in that
        # mode is still honored via effective_device_for_mode below.
        capability_device, capability_note = resolve_effective_device(self.blender_exe, "GPU")
        if capability_note:
            self.log_line.emit(capability_note)
        else:
            self.log_line.emit(f"[TRZX] GPU compute device available: {capability_device}")

        if self.settings.uses_blend_file_settings():
            effective_device_for_mode = capability_device
            note_for_script = capability_note
        else:
            effective_device_for_mode, fallback_msg = resolve_effective_device(
                self.blender_exe, self.settings.device
            )
            note_for_script = fallback_msg
            if fallback_msg and self.settings.device != "CPU":
                self.log_line.emit(fallback_msg)
                self.device_fallback.emit(self.job_id, fallback_msg)
            elif self.settings.device != "CPU":
                self.log_line.emit(f"[TRZX] Using render device: {effective_device_for_mode}")

        # ---------------- "Require GPU Rendering" verification gate ----------------
        # This is the single point every job passes through before Blender is ever
        # launched, so it's where GPU configuration gets verified for every render.
        # If the operator has opted into "Require GPU Rendering" (core.settings_manager,
        # key "require_gpu_rendering"), a job that would end up on CPU - whether
        # because no compatible GPU (OptiX/CUDA/HIP/OneAPI/Metal) was detected on this
        # machine, or because this job's own device setting explicitly asks for CPU -
        # must never be silently downgraded to CPU. Refuse to start the render instead
        # and surface exactly why, both in the job's own error state and the log file.
        #
        # Note (Use Blend File Render Settings mode): TRZX never touches the file's own
        # scene.cycles.device in that mode (see script_builder.py's module docstring),
        # so this gate can only guarantee that compatible GPU hardware is *available*
        # for the file to use - it can't force a file that was saved with CPU selected
        # to render on GPU without violating that mode's "no overrides" contract.
        if settings.get("require_gpu_rendering", False) and effective_device_for_mode == "CPU":
            if not self.settings.uses_blend_file_settings() and self.settings.device == "CPU":
                reason = "This job's Device setting is explicitly set to CPU."
            else:
                reason = note_for_script or capability_note or (
                    "No compatible GPU render device (OptiX/CUDA/HIP/OneAPI/Metal) is "
                    "available on this Blender install."
                )
            error_message = (
                "Require GPU Rendering is enabled, but this job would render on CPU. "
                + reason
            )
            self.log_line.emit(f"[TRZX] {error_message}")
            self.log_line.emit("[TRZX] Render was not started - CPU rendering was not used.")
            log.error(f"Job {self.job_id} blocked by Require GPU Rendering: {reason}")
            self._fail(error_message)
            return

        try:
            self._script_path = write_driver_script(
                self.settings, self.output_path, self.job_id, effective_device_for_mode,
                blender_exe=self.blender_exe, blender_version=blender_version,
                capability_note=note_for_script,
            )
        except Exception as exc:
            self._fail(f"Failed to build render script: {exc}")
            return

        # --factory-startup: the actual render invocation previously loaded
        # the user's normal Blender preferences, which meant every
        # community/third-party add-on the user has enabled globally (not
        # just ones referenced by the .blend file) got registered too -
        # including any add-on whose register()/draw code calls the `gpu`,
        # `gpu_extras`, or `bgl` viewport-drawing APIs unconditionally.
        # Those APIs need a live GPU drawing context that simply doesn't
        # exist under `-b`, so Blender raised
        # "SystemError: GPU functions for drawing are not available in
        # background mode" even though the render itself completed fine.
        #
        # render.gpu_detector's detection script already runs with
        # --factory-startup and still reads Cycles device info correctly
        # (Cycles is a bundled engine, not a user add-on, so it's enabled
        # under factory settings regardless). Using the same flag here
        # keeps every user add-on's viewport-drawing code from ever being
        # registered during a headless render.
        #
        # IMPORTANT: --factory-startup also resets Blender's *user
        # preferences*, which is where enabled GPU compute devices live
        # (not in the .blend file). That side effect is compensated for
        # explicitly, in the driver script itself, by re-enabling whatever
        # GPU backend was resolved above - see script_builder.py's module
        # docstring. Engine/samples/etc. render settings are untouched by
        # any of this.
        args = ["--factory-startup", "-b", self.blend_file, "--python", self._script_path]
        if self.settings.uses_blend_file_settings():
            # The driver script itself calls bpy.ops.render.render(...) so
            # Blender renders using the file's own saved frame range/type.
            # No -a/-f flag here - passing one would tell Blender to *also*
            # auto-render via the CLI mechanism, rendering everything twice.
            pass
        elif self.settings.render_animation:
            args += ["-a"]
        else:
            args += ["-f", str(self.settings.frame_start)]

        if self.settings.uses_blend_file_settings():
            # We don't override (and therefore don't know) the .blend
            # file's own frame range, so the true frame count is unknown
            # up front. Start at 0 ("unknown") and let it grow live as
            # "Fra:" lines stream in, rather than showing a misleading
            # percentage the whole render.
            self.total_frames = 0
        else:
            self.total_frames = max(1, self.settings.frame_end - self.settings.frame_start + 1) \
                if self.settings.render_animation else 1

        log.info(f"Launching render job {self.job_id}: {self.blender_exe} {' '.join(args)}")
        self.log_line.emit(f"$ {self.blender_exe} {' '.join(args)}")

        self._process = QProcess(self)
        self._process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        if os.name == "nt":
            try:
                def _hide_console(proc_args):
                    proc_args.flags |= 0x08000000  # CREATE_NO_WINDOW
                self._process.setCreateProcessArgumentsModifier(_hide_console)
            except Exception:
                pass  # Cosmetic only - a stray console window won't break rendering.

        self._process.readyReadStandardOutput.connect(self._on_ready_read)
        self._process.finished.connect(self._on_finished)
        self._process.errorOccurred.connect(self._on_error_occurred)
        self._process.start(self.blender_exe, args)
        self._stall_timer.start(_STALL_WARNING_MS)

    # ------------------------------------------------------------------
    # Control
    # ------------------------------------------------------------------
    def request_stop(self):
        self._stop_requested = True
        self._terminate_process()

    def request_skip(self):
        self._skip_requested = True
        self._terminate_process()

    def _terminate_process(self):
        if not self._process or self._process.state() == QProcess.ProcessState.NotRunning:
            return
        # A suspended process won't respond to terminate()/kill() promptly
        # on Windows, so make sure it's running before asking it to stop.
        if self._paused:
            self._resume_os_process()
        self._process.terminate()
        QTimer.singleShot(_TERMINATE_GRACE_MS, self._force_kill_if_still_running)

    def _force_kill_if_still_running(self):
        if self._process and self._process.state() != QProcess.ProcessState.NotRunning:
            log.warning(f"Render job {self.job_id} did not stop gracefully; killing process.")
            self._process.kill()

    def force_kill(self):
        """Immediate, synchronous stop - used on application shutdown."""
        if self._process and self._process.state() != QProcess.ProcessState.NotRunning:
            if self._paused:
                self._resume_os_process()
            self._process.kill()
            self._process.waitForFinished(2000)

    def wait_for_process(self, timeout_ms: int = 3000) -> bool:
        """Blocks (via QProcess's own wait, not a Python thread) until the
        process exits or the timeout elapses. Used when the app needs a
        clean, deterministic shutdown (e.g. closing the main window)."""
        if not self._process:
            return True
        return self._process.waitForFinished(timeout_ms)

    # ------------------------------------------------------------------
    # Pause / Resume
    # ------------------------------------------------------------------
    # Unlike the old thread-based implementation (which could only pause
    # *between* Blender's own stdout lines, i.e. between frames), we
    # suspend the actual OS process, so this now works mid-frame too.
    def pause(self):
        if self._paused or not self._process:
            return
        self._paused = True
        self._suspend_os_process()

    def resume(self):
        if not self._paused:
            return
        self._paused = False
        self._resume_os_process()

    def _suspend_os_process(self):
        pid = self._pid()
        if pid is None:
            return
        try:
            import psutil
            psutil.Process(pid).suspend()
            self.log_line.emit("[TRZX] Render paused.")
        except Exception as exc:
            log.warning(f"Could not suspend render process for job {self.job_id}: {exc}")
            self.log_line.emit(f"[TRZX] Pause is unavailable on this system: {exc}")
            self._paused = False

    def _resume_os_process(self):
        pid = self._pid()
        if pid is None:
            return
        try:
            import psutil
            psutil.Process(pid).resume()
            self.log_line.emit("[TRZX] Render resumed.")
        except Exception as exc:
            log.warning(f"Could not resume render process for job {self.job_id}: {exc}")
            self.log_line.emit(f"[TRZX] Failed to resume the render process: {exc}")

    def _pid(self) -> Optional[int]:
        if not self._process or self._process.state() == QProcess.ProcessState.NotRunning:
            return None
        pid = self._process.processId()
        return int(pid) if pid else None

    # ------------------------------------------------------------------
    # QProcess signal handlers
    # ------------------------------------------------------------------
    def _on_stall_warning(self):
        # Only fires once per job; harmless if the render finished in the
        # meantime since _emit_finished_error/finished_ok are already
        # guarded by _finished_emitted.
        if self._finished_emitted or self._stall_warned:
            return
        self._stall_warned = True
        self.log_line.emit(
            "[TRZX] Still waiting on Blender - no output yet. If this is the "
            "first GPU render on this machine (especially on a recently "
            "released NVIDIA GPU), Blender may be silently compiling CUDA/"
            "OptiX kernels for your card, which can take several minutes. "
            "This is not a crash; the job will continue automatically. If "
            "it never progresses, try switching this job's device to CPU "
            "or updating your NVIDIA driver."
        )

    def _on_ready_read(self):
        if not self._process:
            return
        # Any real output means Blender is alive and doing something -
        # reset the stall watchdog so a later, genuinely stuck phase (e.g.
        # a long GPU denoise pass) can still get flagged independently.
        self._stall_timer.stop()
        self._stall_timer.start(_STALL_WARNING_MS)
        data = bytes(self._process.readAllStandardOutput()).decode("utf-8", errors="replace")
        self._stdout_buffer += data
        while True:
            newline_idx = self._stdout_buffer.find("\n")
            if newline_idx == -1:
                break
            line, self._stdout_buffer = (
                self._stdout_buffer[:newline_idx],
                self._stdout_buffer[newline_idx + 1:],
            )
            line = line.rstrip("\r")
            if not line:
                continue
            self.log_line.emit(line)
            self._parse_progress(line)
            self._parse_debug_line(line)

    def _on_error_occurred(self, error):
        # QProcess.ProcessError.FailedToStart fires when the executable
        # itself couldn't be launched at all; other errors are typically
        # followed by `finished` with a non-zero/crash status, which
        # _on_finished already reports, so avoid emitting twice.
        if error == QProcess.ProcessError.FailedToStart:
            self._fail(f"Failed to launch Blender: {self._process.errorString() if self._process else error}")

    def _on_finished(self, exit_code: int, exit_status):
        self._stall_timer.stop()
        if self._finished_emitted:
            return
        # Flush anything left in the buffer without a trailing newline.
        if self._stdout_buffer.strip():
            self.log_line.emit(self._stdout_buffer.strip())
            self._stdout_buffer = ""

        self._cleanup_script()

        if self._stop_requested:
            self._emit_finished_error("Stopped by user")
        elif self._skip_requested:
            self._emit_finished_error("Skipped by user")
        elif exit_status == QProcess.ExitStatus.CrashExit:
            self._emit_finished_error("Blender process crashed or was terminated unexpectedly")
        elif exit_code == 0:
            self._finished_emitted = True
            self.finished_ok.emit(self.job_id)
        else:
            self._emit_finished_error(f"Blender exited with code {exit_code}")

    def _parse_debug_line(self, line: str):
        """
        Handles the single JSON debug line the driver script prints right
        before rendering starts (see script_builder.py's DEBUG_MARKER).
        Logs the full device/engine snapshot and, if the scene wanted GPU
        but no compute device ended up enabled/available, surfaces that
        as a device_fallback signal - this is the only place "Use Blend
        File Render Settings" mode gets a chance to report a device
        problem at all, since TRZX never touches that mode's own
        settings otherwise.
        """
        if not line.startswith(DEBUG_MARKER):
            return
        try:
            info = json.loads(line[len(DEBUG_MARKER):])
        except Exception as exc:
            log.warning(f"Could not parse render debug line for job {self.job_id}: {exc}")
            return

        log.info(
            f"Job {self.job_id} render device snapshot: "
            f"engine={info.get('render_engine')} "
            f"cycles_device={info.get('cycles_device')} "
            f"compute_device_type={info.get('compute_device_type')} "
            f"active_devices={info.get('active_devices')} "
            f"settings_overridden={info.get('settings_overridden')} "
            f"device_capability_restored={info.get('device_capability_restored')} "
            f"final_device={info.get('final_device')}"
        )

        final_device = info.get("final_device", "")
        if isinstance(final_device, str) and final_device.startswith("CPU (scene requests GPU"):
            note = info.get("capability_note") or (
                "Blender's Cycles device preferences have no GPU enabled or "
                "available on this machine - rendering on CPU."
            )
            self.log_line.emit(f"[TRZX] {note}")
            self.device_fallback.emit(self.job_id, note)

    def _parse_progress(self, line: str):
        frame_match = FRAME_LINE_RE.search(line)
        if frame_match:
            current_frame = int(frame_match.group(1))
            if self.total_frames <= 0:
                # Unknown total (Blend File Render Settings mode): report
                # the total as "at least this many so far" so the UI can
                # show live progress without a misleading percentage.
                self.total_frames = current_frame
            self.frame_progress.emit(current_frame, self.total_frames)

        sample_match = SAMPLE_LINE_RE.search(line)
        if sample_match:
            current, total = sample_match.groups()
            self.sample_progress.emit(int(current), int(total))

        saved_match = SAVED_LINE_RE.search(line)
        if saved_match:
            self.frame_saved.emit(saved_match.group(1))

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _fail(self, message: str):
        self._stall_timer.stop()
        self._cleanup_script()
        self._emit_finished_error(message)

    def _emit_finished_error(self, message: str):
        if self._finished_emitted:
            return
        self._finished_emitted = True
        self.finished_error.emit(self.job_id, message)

    def _cleanup_script(self):
        try:
            if self._script_path and os.path.exists(self._script_path):
                os.remove(self._script_path)
        except Exception:
            pass
