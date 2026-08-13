"""
queue/render_job.py
----------------------
Data model for a single item in the render queue: a .blend file paired
with its own RenderSettings, Blender executable choice, status, and
runtime statistics.
"""

import os
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from render.render_settings import RenderSettings


class JobStatus(Enum):
    QUEUED = "Queued"
    RENDERING = "Rendering"
    PAUSED = "Paused"
    COMPLETED = "Completed"
    FAILED = "Failed"
    SKIPPED = "Skipped"
    STOPPED = "Stopped"


@dataclass
class RenderJob:
    blend_path: str
    blender_exe: str = ""
    settings: RenderSettings = field(default_factory=RenderSettings)

    job_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    status: JobStatus = JobStatus.QUEUED
    blender_version: str = "Unknown"

    thumbnail_path: Optional[str] = None
    error_message: str = ""

    current_frame: int = 0
    total_frames: int = 0
    current_sample: int = 0
    total_samples: int = 0

    start_time: Optional[float] = None
    end_time: Optional[float] = None
    retry_count: int = 0

    last_output_file: Optional[str] = None

    @property
    def file_name(self) -> str:
        return os.path.basename(self.blend_path)

    @property
    def progress_percent(self) -> float:
        if self.total_frames <= 0:
            return 0.0
        return min(100.0, (self.current_frame / self.total_frames) * 100.0)

    @property
    def elapsed_seconds(self) -> float:
        if self.start_time is None:
            return 0.0
        end = self.end_time or time.time()
        return end - self.start_time

    @property
    def eta_seconds(self) -> Optional[float]:
        if self.current_frame <= 0 or self.total_frames <= 0:
            return None
        elapsed = self.elapsed_seconds
        rate = elapsed / self.current_frame
        remaining_frames = self.total_frames - self.current_frame
        return rate * remaining_frames

    def resolved_output_path(self) -> str:
        """
        Builds the full output filepath prefix Blender should render to,
        honoring output_folder / auto_create_folder / file_name_prefix.
        """
        settings = self.settings
        folder = settings.output_folder or os.path.dirname(self.blend_path)
        if settings.auto_create_folder:
            os.makedirs(folder, exist_ok=True)
        prefix = settings.file_name_prefix or os.path.splitext(self.file_name)[0] + "_"
        return os.path.join(folder, prefix)

    def to_dict(self) -> dict:
        return {
            "blend_path": self.blend_path,
            "blender_exe": self.blender_exe,
            "settings": self.settings.to_dict(),
            "job_id": self.job_id,
            "status": self.status.value,
            "blender_version": self.blender_version,
            "thumbnail_path": self.thumbnail_path,
            "error_message": self.error_message,
            "retry_count": self.retry_count,
        }

    @staticmethod
    def from_dict(d: dict) -> "RenderJob":
        job = RenderJob(
            blend_path=d["blend_path"],
            blender_exe=d.get("blender_exe", ""),
            settings=RenderSettings.from_dict(d.get("settings", {})),
            job_id=d.get("job_id", str(uuid.uuid4())),
            blender_version=d.get("blender_version", "Unknown"),
            thumbnail_path=d.get("thumbnail_path"),
            error_message=d.get("error_message", ""),
            retry_count=d.get("retry_count", 0),
        )
        try:
            job.status = JobStatus(d.get("status", "Queued"))
        except ValueError:
            job.status = JobStatus.QUEUED
        # Any job that was mid-render when the app closed/crashed gets
        # reset to Queued so "recover crashed queue" can pick it back up.
        if job.status in (JobStatus.RENDERING, JobStatus.PAUSED):
            job.status = JobStatus.QUEUED
        return job
