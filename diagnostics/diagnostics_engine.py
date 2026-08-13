"""
diagnostics/diagnostics_engine.py
------------------------------------
Orchestrates a full Queue Diagnostics (pre-flight) pass: runs the fast
filesystem/settings checks, the queue-wide conflict checks, the shared
hardware checks, and (when the fast checks allow it) a deep Blender-side
inspection of each .blend file - then rolls everything up into a
QueueDiagnosticsSummary the results UI can render.

Mirrors the existing app's convention (see render/render_engine.py,
render/gpu_detector.py) of using QProcess + nested QEventLoop rather
than a QThread, so it can emit live progress signals while still
blocking synchronously between UI-thread calls.
"""

import os
from typing import List, Optional

from PySide6.QtCore import QObject, Signal

from diagnostics import queue_checks
from diagnostics.blend_inspector import inspect_blend_file, BlendInspectionResult
from diagnostics.models import DiagnosticItem, DiagStatus, JobDiagnosticReport, QueueDiagnosticsSummary
from queue.render_job import RenderJob
from utils.logger import get_logger

log = get_logger("diagnostics_engine")


def _blend_inspection_items(job: RenderJob, result: BlendInspectionResult) -> List[DiagnosticItem]:
    items = []

    if result.process_error:
        items.append(DiagnosticItem(
            "Blend File", "Scene Loads Successfully", DiagStatus.WARN,
            f"Could not run a deep inspection of this file: {result.process_error}",
            "TRZX will still attempt to render it, but asset/scene checks were skipped.",
        ))
        return items

    if not result.opened:
        items.append(DiagnosticItem(
            "Blend File", "Scene Loads Successfully", DiagStatus.FAIL,
            f"Blender could not open this file: {result.open_error or 'unknown error'}.",
            "Re-save the file from a working copy of Blender, or restore from a backup.",
        ))
        return items

    items.append(DiagnosticItem(
        "Blend File", "Scene Loads Successfully", DiagStatus.PASS,
        "The scene opened successfully in Blender.",
    ))

    items.append(DiagnosticItem(
        "Rendering", "Scene Exists", DiagStatus.PASS if result.scene_exists else DiagStatus.FAIL,
        "An active scene was found." if result.scene_exists else "No active scene found in this file.",
        "" if result.scene_exists else "Open the file in Blender and confirm a scene is set active.",
    ))
    items.append(DiagnosticItem(
        "Rendering", "View Layer Exists", DiagStatus.PASS if result.view_layer_exists else DiagStatus.FAIL,
        "At least one view layer is configured." if result.view_layer_exists
        else "No view layers are configured for the active scene.",
        "" if result.view_layer_exists else "Add a view layer to the scene in Blender.",
    ))
    items.append(DiagnosticItem(
        "Rendering", "Camera Exists", DiagStatus.PASS if result.camera_exists else DiagStatus.FAIL,
        f"Active camera: {result.engine or 'scene'} camera found." if result.camera_exists
        else "The active scene has no camera assigned.",
        "" if result.camera_exists else "Assign a camera to the scene (Scene Properties > Camera).",
    ))

    if job.settings.uses_blend_file_settings() and result.frame_start is not None and result.frame_end is not None:
        items.append(DiagnosticItem(
            "Rendering", "Frame Range Valid",
            DiagStatus.PASS if result.frame_start <= result.frame_end else DiagStatus.FAIL,
            f"Blend file's own frame range: {result.frame_start}-{result.frame_end}.",
            "" if result.frame_start <= result.frame_end
            else "Fix the frame range inside the .blend file (Output Properties > Frame Range).",
        ))

    def _asset_item(name: str, missing: list, category_hint: str, fix: str):
        if missing:
            sample = ", ".join(missing[:3])
            more = f" (+{len(missing) - 3} more)" if len(missing) > 3 else ""
            items.append(DiagnosticItem(
                "Assets", name, DiagStatus.WARN,
                f"{len(missing)} missing {category_hint}: {sample}{more}",
                fix,
            ))
        else:
            items.append(DiagnosticItem(
                "Assets", name, DiagStatus.PASS,
                f"No missing {category_hint} found.",
            ))

    _asset_item("Missing Textures", result.missing_textures, "texture file(s)",
                "Re-link textures via File > External Data > Find Missing Files, or pack them into the .blend.")
    _asset_item("Missing Linked Libraries", result.missing_libraries, "linked library file(s)",
                "Re-link libraries via File > External Data > Find Missing Files.")
    _asset_item("Missing Geometry Caches", result.missing_geometry_caches, "geometry cache file(s)",
                "Re-bake or re-link mesh cache modifiers to a valid cache location.")
    _asset_item("Missing Simulation Caches", result.missing_simulation_caches, "simulation cache file(s)",
                "Re-bake physics/simulation caches for this file.")
    _asset_item("Missing Alembic/USD Files", result.missing_alembic_usd, "Alembic/USD file(s)",
                "Re-link the Alembic/USD cache path or re-export the cache.")
    _asset_item("Missing External References", result.missing_external_refs, "external reference(s)",
                "Re-link the missing files via File > External Data > Find Missing Files.")

    return items


class QueueDiagnosticsEngine(QObject):
    """Runs a full pre-flight check over a list of queued jobs."""

    progress = Signal(int, int, str)          # current (1-based), total, job file name
    job_checked = Signal(object)               # JobDiagnosticReport
    finished = Signal(object)                  # QueueDiagnosticsSummary

    def __init__(self, installations: list, parent=None):
        super().__init__(parent)
        self.installations = installations
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self, jobs: List[RenderJob]) -> QueueDiagnosticsSummary:
        self._cancelled = False
        summary = QueueDiagnosticsSummary()

        if not jobs:
            self.finished.emit(summary)
            return summary

        queue_wide_items = queue_checks.check_queue_wide(jobs)

        # Hardware checks only need to run once per diagnostics pass; use
        # whichever job has a valid, existing Blender executable so a
        # single unassigned job at the front of the queue doesn't make
        # every other job's hardware section look broken.
        hw_exe = next((j.blender_exe for j in jobs if j.blender_exe and os.path.isfile(j.blender_exe)), "")
        shared_hw_items: List[DiagnosticItem] = queue_checks.check_hardware(hw_exe)

        total = len(jobs)
        for idx, job in enumerate(jobs, start=1):
            if self._cancelled:
                summary.cancelled = True
                break

            self.progress.emit(idx, total, job.file_name)

            items: List[DiagnosticItem] = []
            items.extend(queue_checks.check_blender(job, self.installations))
            blend_items, ok_to_inspect = queue_checks.check_blend_file_basic(job)
            items.extend(blend_items)
            items.extend(queue_checks.check_output(job))
            items.extend(queue_checks.check_rendering_settings(job))
            items.extend(shared_hw_items)

            if ok_to_inspect and job.blender_exe:
                try:
                    result = inspect_blend_file(job.blender_exe, job.blend_path)
                except Exception as exc:
                    log.warning(f"Blend inspection crashed for {job.blend_path}: {exc}")
                    result = BlendInspectionResult(process_error=str(exc))
                items.extend(_blend_inspection_items(job, result))
            elif ok_to_inspect and not job.blender_exe:
                items.append(DiagnosticItem(
                    "Blend File", "Scene Loads Successfully", DiagStatus.WARN,
                    "Skipped deep scene inspection - no Blender executable assigned.",
                    "Assign a Blender installation to this job to enable full diagnostics.",
                ))

            items.extend(queue_wide_items.get(job.job_id, []))

            report = JobDiagnosticReport(job_id=job.job_id, file_name=job.file_name, items=items)
            summary.reports.append(report)
            self.job_checked.emit(report)

        self.finished.emit(summary)
        return summary
