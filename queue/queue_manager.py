"""
queue/queue_manager.py
-------------------------
The central orchestrator: owns the ordered list of RenderJob objects,
drives the RenderWorker for whichever job is active, and exposes Qt
signals the main window binds to for the queue table, progress bars,
and statistics panel.

Responsibilities:
    - add / remove / duplicate / reorder jobs
    - save / load / autosave the queue as JSON
    - pause / resume / stop / skip / retry-failed
    - automatically advance to the next queued job
"""

import json
import os
import time
from typing import List, Optional

from PySide6.QtCore import QObject, Signal

from core.app_config import QUEUE_AUTOSAVE_FILE
from core.settings_manager import settings
from queue.render_job import RenderJob, JobStatus
from render.render_engine import RenderWorker
from utils.logger import get_logger

log = get_logger("queue_manager")


class QueueManager(QObject):
    jobs_changed = Signal()                    # queue contents/order changed -> refresh table
    job_status_changed = Signal(str)            # job_id
    job_progress = Signal(str, int, int)        # job_id, current_frame, total_frames
    job_sample_progress = Signal(str, int, int)  # job_id, current_sample, total_samples
    job_log_line = Signal(str, str)             # job_id, line
    overall_progress = Signal(int, int)         # completed_jobs, total_jobs
    queue_finished = Signal()
    job_frame_saved = Signal(str, str)          # job_id, filepath
    job_device_fallback = Signal(str, str)      # job_id, human-readable reason

    def __init__(self, parent=None):
        super().__init__(parent)
        self.jobs: List[RenderJob] = []
        self._active_worker: Optional[RenderWorker] = None
        self._active_job: Optional[RenderJob] = None
        self._queue_running = False
        self._queue_paused = False

        if settings.get("recover_crashed_queue", True):
            self._try_recover_autosave()

    # ------------------------------------------------------------------
    # Job list management
    # ------------------------------------------------------------------
    def add_job(self, job: RenderJob, index: Optional[int] = None):
        if index is None:
            self.jobs.append(job)
        else:
            self.jobs.insert(index, job)
        self._autosave()
        self.jobs_changed.emit()

    def remove_job(self, job_id: str):
        if self._active_job and self._active_job.job_id == job_id:
            log.warning("Cannot remove the job that is currently rendering; stop it first.")
            return
        self.jobs = [j for j in self.jobs if j.job_id != job_id]
        self._autosave()
        self.jobs_changed.emit()

    def duplicate_job(self, job_id: str):
        for i, j in enumerate(self.jobs):
            if j.job_id == job_id:
                clone = RenderJob(
                    blend_path=j.blend_path,
                    blender_exe=j.blender_exe,
                    settings=j.settings.clone(),
                    blender_version=j.blender_version,
                    thumbnail_path=j.thumbnail_path,
                )
                self.jobs.insert(i + 1, clone)
                self._autosave()
                self.jobs_changed.emit()
                return

    def move_job(self, job_id: str, new_index: int):
        idx = next((i for i, j in enumerate(self.jobs) if j.job_id == job_id), None)
        if idx is None:
            return
        job = self.jobs.pop(idx)
        new_index = max(0, min(new_index, len(self.jobs)))
        self.jobs.insert(new_index, job)
        self._autosave()
        self.jobs_changed.emit()

    def clear_completed(self):
        self.jobs = [j for j in self.jobs if j.status != JobStatus.COMPLETED]
        self._autosave()
        self.jobs_changed.emit()

    def get_job(self, job_id: str) -> Optional[RenderJob]:
        return next((j for j in self.jobs if j.job_id == job_id), None)

    # ------------------------------------------------------------------
    # Save / Load
    # ------------------------------------------------------------------
    def save_to_file(self, path: str):
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump([j.to_dict() for j in self.jobs], f, indent=2)
            log.info(f"Queue saved to {path}")
        except Exception as exc:
            log.error(f"Failed to save queue: {exc}")
            raise

    def load_from_file(self, path: str, append: bool = False):
        try:
            with open(path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            loaded_jobs = [RenderJob.from_dict(d) for d in raw]
            self.jobs = self.jobs + loaded_jobs if append else loaded_jobs
            self._autosave()
            self.jobs_changed.emit()
            log.info(f"Queue loaded from {path} ({len(loaded_jobs)} job(s))")
        except Exception as exc:
            log.error(f"Failed to load queue: {exc}")
            raise

    def get_jobs_snapshot(self) -> list:
        """Serializes the current job list to plain dicts, for embedding
        in a .trzx project file (see core/project_manager.py)."""
        return [j.to_dict() for j in self.jobs]

    def load_jobs_snapshot(self, raw: list, autosave: bool = True):
        """Replaces the job list from previously-serialized dicts (e.g.
        the "jobs" array of a .trzx project file). Unlike load_from_file,
        this takes an already-parsed list rather than reading a file."""
        if self.is_running:
            log.warning("Cannot load a project snapshot while the queue is rendering.")
            return
        self.jobs = [RenderJob.from_dict(d) for d in raw]
        if autosave:
            self._autosave()
        self.jobs_changed.emit()

    def new_queue(self):
        """Clears the queue entirely (used by File > New Project)."""
        if self.is_running:
            log.warning("Cannot start a new project while the queue is rendering.")
            return
        self.jobs = []
        self._autosave()
        self.jobs_changed.emit()

    def _autosave(self):
        if not settings.get("autosave_queue", True):
            return
        try:
            self.save_to_file(QUEUE_AUTOSAVE_FILE)
        except Exception:
            pass  # Autosave failures should never interrupt the user.

    def _try_recover_autosave(self):
        if os.path.exists(QUEUE_AUTOSAVE_FILE):
            try:
                self.load_from_file(QUEUE_AUTOSAVE_FILE)
                log.info("Recovered queue from previous session (crash recovery).")
            except Exception as exc:
                log.warning(f"Could not recover autosaved queue: {exc}")

    # ------------------------------------------------------------------
    # Playback control
    # ------------------------------------------------------------------
    def start_queue(self):
        if self._queue_running:
            return
        self._queue_running = True
        self._queue_paused = False
        log.info("Queue started")
        self._advance()

    def pause_queue(self):
        self._queue_paused = True
        if self._active_worker:
            self._active_worker.pause()
            if self._active_job:
                self._active_job.status = JobStatus.PAUSED
                self.job_status_changed.emit(self._active_job.job_id)

    def resume_queue(self):
        self._queue_paused = False
        if self._active_worker:
            self._active_worker.resume()
            if self._active_job:
                self._active_job.status = JobStatus.RENDERING
                self.job_status_changed.emit(self._active_job.job_id)
        elif self._queue_running:
            self._advance()

    def stop_queue(self, wait_ms: int = 0):
        self._queue_running = False
        self._queue_paused = False
        if self._active_worker:
            self._active_worker.request_stop()
            if wait_ms:
                self._active_worker.wait_for_process(wait_ms)

    def shutdown(self, timeout_ms: int = 3000):
        """
        Called when the main window is closing: makes sure no Blender
        process is left running or half-finished, and that the QProcess
        wrapper for it is torn down cleanly before the app exits.
        """
        self._queue_running = False
        self._queue_paused = False
        if self._active_worker:
            self._active_worker.request_stop()
            self._active_worker.wait_for_process(timeout_ms)
            self._active_worker.force_kill()
            self._active_worker.deleteLater()
            self._active_worker = None

    def skip_current(self):
        if self._active_worker:
            self._active_worker.request_skip()

    def retry_failed(self):
        for j in self.jobs:
            if j.status in (JobStatus.FAILED, JobStatus.STOPPED, JobStatus.SKIPPED):
                j.status = JobStatus.QUEUED
                j.retry_count += 1
                j.error_message = ""
        self.jobs_changed.emit()
        if not self._queue_running:
            self.start_queue()

    @property
    def is_running(self) -> bool:
        return self._queue_running

    @property
    def is_paused(self) -> bool:
        return self._queue_paused

    # ------------------------------------------------------------------
    # Internal render pipeline
    # ------------------------------------------------------------------
    def _advance(self):
        if not self._queue_running or self._queue_paused:
            return

        next_job = next((j for j in self.jobs if j.status == JobStatus.QUEUED), None)
        if next_job is None:
            self._queue_running = False
            self._active_job = None
            log.info("Queue finished - no more queued jobs.")
            self.queue_finished.emit()
            return

        self._run_job(next_job)

    def _run_job(self, job: RenderJob):
        if not job.blender_exe or not os.path.isfile(job.blender_exe):
            job.status = JobStatus.FAILED
            job.error_message = "No valid Blender executable assigned to this job."
            self.job_status_changed.emit(job.job_id)
            self._advance()
            return

        job.status = JobStatus.RENDERING
        job.start_time = time.time()
        if job.settings.uses_blend_file_settings():
            # Frame range comes from the .blend file itself, not from
            # TRZX settings, so the true total is unknown until Blender
            # starts printing "Fra:" progress lines.
            job.total_frames = 0
        else:
            job.total_frames = (job.settings.frame_end - job.settings.frame_start + 1) \
                if job.settings.render_animation else 1
        self.job_status_changed.emit(job.job_id)

        self._active_job = job
        output_prefix = job.resolved_output_path()

        worker = RenderWorker(
            job_id=job.job_id,
            blend_file=job.blend_path,
            blender_exe=job.blender_exe,
            settings=job.settings,
            output_path=output_prefix,
        )
        worker.frame_progress.connect(self._on_frame_progress)
        worker.sample_progress.connect(self._on_sample_progress)
        worker.log_line.connect(lambda line, jid=job.job_id: self.job_log_line.emit(jid, line))
        worker.frame_saved.connect(lambda path, jid=job.job_id: self.job_frame_saved.emit(jid, path))
        worker.device_fallback.connect(self.job_device_fallback.emit)
        worker.finished_ok.connect(self._on_job_finished_ok)
        worker.finished_error.connect(self._on_job_finished_error)

        self._active_worker = worker
        worker.start()

    def _on_frame_progress(self, current: int, total: int):
        if self._active_job:
            self._active_job.current_frame = current
            self._active_job.total_frames = total
            self.job_progress.emit(self._active_job.job_id, current, total)

    def _on_sample_progress(self, current: int, total: int):
        if self._active_job:
            self._active_job.current_sample = current
            self._active_job.total_samples = total
            self.job_sample_progress.emit(self._active_job.job_id, current, total)

    def _on_job_finished_ok(self, job_id: str):
        job = self.get_job(job_id)
        if job:
            job.status = JobStatus.COMPLETED
            job.end_time = time.time()
            self.job_status_changed.emit(job_id)
        self._finish_active_and_continue()

    def _on_job_finished_error(self, job_id: str, message: str):
        job = self.get_job(job_id)
        if job:
            job.end_time = time.time()
            if message == "Skipped by user":
                job.status = JobStatus.SKIPPED
            elif message == "Stopped by user":
                job.status = JobStatus.STOPPED
            else:
                job.status = JobStatus.FAILED
            job.error_message = message
            self.job_status_changed.emit(job_id)
        self._finish_active_and_continue()

    def _finish_active_and_continue(self):
        if self._active_worker:
            # The QProcess has already finished by the time we get here
            # (finished_ok/finished_error only fire from _on_finished), so
            # this is a same-thread, no-wait cleanup - not a blocking call.
            self._active_worker.deleteLater()
        self._active_worker = None
        self._active_job = None
        self._autosave()

        completed = sum(1 for j in self.jobs if j.status == JobStatus.COMPLETED)
        self.overall_progress.emit(completed, len(self.jobs))

        if self._queue_running and not self._queue_paused:
            self._advance()
