"""
core/project_manager.py
--------------------------
TRZX's native project file format (.trzx): a single JSON-based file
comparable to .blend / .aep / .prproj that captures an entire render
queue "project" - the job list (with per-job settings and status),
the Global Settings panel state, and misc app/project-level settings.

This module is intentionally UI-agnostic (no Qt) so it can be unit
tested on its own. ui/main_window.py wires it up to the File menu,
QueueManager, and GlobalSettingsPanel.

IMPORTANT: this is completely separate from QUEUE_AUTOSAVE_FILE, which
remains pure crash-recovery scratch data (see queue/queue_manager.py).
Saving/loading a .trzx project never touches the autosave file's
identity, and opening the app never opens a .trzx file automatically -
only the autosave recovery path does that, unaffected by any of this.
"""

import json
import os
import time
from typing import Any, Dict, List, Optional

from core.app_config import (
    PROJECT_FILE_EXTENSION, PROJECT_VERSION, CREATED_WITH, RECENT_PROJECTS_FILE,
)
from core.settings_manager import settings
from render.render_settings import RenderSettings
from diagnostics.models import QueueDiagnosticsSummary
from utils.logger import get_logger

log = get_logger("project_manager")


class ProjectLoadError(Exception):
    """Raised when a .trzx file can't be read or parsed."""


# ---------------------------------------------------------------------------
# Serialize / deserialize the in-memory project state <-> plain dict
# ---------------------------------------------------------------------------

def build_project_dict(
    jobs: List[dict],
    global_render_settings: RenderSettings,
    queue_notes: str = "",
    diagnostics_summary: Optional[QueueDiagnosticsSummary] = None,
) -> Dict[str, Any]:
    """Assembles the full JSON-serializable project document.

    `jobs` is expected to already be a list of plain dicts (see
    QueueManager.get_jobs_snapshot()), since RenderJob.to_dict() already
    covers queue order, blend paths, assigned Blender version/exe,
    per-job output settings/overrides, frame ranges, the Original Blend
    Settings toggle (settings.render_mode), and render status.
    """
    return {
        "projectVersion": PROJECT_VERSION,
        "createdWith": CREATED_WITH,
        "savedAt": time.time(),
        "jobs": jobs,
        "settings": {
            "global_render_settings": global_render_settings.to_dict(),
            "auto_zip_output": settings.get("auto_zip_output", False),
            "default_render_mode": settings.get("default_render_mode", "GLOBAL"),
            "queue_notes": queue_notes or "",
        },
        # Optional: last "Check Queue" results, purely informational on
        # reload - a project must always be re-checked before rendering.
        "diagnostics": diagnostics_summary.to_dict() if diagnostics_summary else None,
    }


class LoadedProject:
    """Plain result container returned by load_project_file()."""

    def __init__(self, data: Dict[str, Any]):
        self.raw = data
        self.project_version: str = data.get("projectVersion", PROJECT_VERSION)
        self.created_with: str = data.get("createdWith", "")
        self.jobs: List[dict] = data.get("jobs", [])

        proj_settings = data.get("settings", {}) or {}
        self.global_render_settings = RenderSettings.from_dict(
            proj_settings.get("global_render_settings", {}) or {}
        )
        self.auto_zip_output: bool = proj_settings.get("auto_zip_output", False)
        self.default_render_mode: str = proj_settings.get("default_render_mode", "GLOBAL")
        self.queue_notes: str = proj_settings.get("queue_notes", "")

        diag = data.get("diagnostics")
        self.diagnostics_summary: Optional[QueueDiagnosticsSummary] = (
            QueueDiagnosticsSummary.from_dict(diag) if diag else None
        )


# ---------------------------------------------------------------------------
# Versioning / migration
# ---------------------------------------------------------------------------
# projectVersion lets future TRZX releases detect and upgrade older
# .trzx files instead of failing to open them. Add a migration step
# here each time PROJECT_VERSION is bumped; _migrate() always returns
# a dict shaped like the CURRENT version.

def _migrate(data: Dict[str, Any]) -> Dict[str, Any]:
    version = data.get("projectVersion", "1.0")

    if version == PROJECT_VERSION:
        return data

    # Example shape for a future migration:
    # if version == "1.0":
    #     data = _migrate_1_0_to_1_1(data)
    #     version = "1.1"

    log.warning(
        f"Opening .trzx project saved with version {version}, "
        f"current version is {PROJECT_VERSION}. No migration path is "
        f"registered for this jump; loading it as-is."
    )
    data["projectVersion"] = data.get("projectVersion", version)
    return data


# ---------------------------------------------------------------------------
# File I/O
# ---------------------------------------------------------------------------

def normalize_project_path(path: str) -> str:
    if not path.lower().endswith(PROJECT_FILE_EXTENSION):
        path += PROJECT_FILE_EXTENSION
    return path


def save_project_file(path: str, project_dict: Dict[str, Any]) -> None:
    path = normalize_project_path(path)
    tmp_path = path + ".tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(project_dict, f, indent=2)
        os.replace(tmp_path, path)  # atomic on both POSIX and Windows
        log.info(f"Project saved to {path}")
    except Exception as exc:
        log.error(f"Failed to save project: {exc}")
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        raise


def load_project_file(path: str) -> LoadedProject:
    if not os.path.isfile(path):
        raise ProjectLoadError(f"Project file not found: {path}")
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        raise ProjectLoadError(f"Could not read project file: {exc}") from exc

    if not isinstance(raw, dict) or "jobs" not in raw:
        raise ProjectLoadError("This file isn't a valid TRZX project (.trzx).")

    raw = _migrate(raw)
    try:
        return LoadedProject(raw)
    except Exception as exc:
        raise ProjectLoadError(f"Project file is malformed: {exc}") from exc


# ---------------------------------------------------------------------------
# Recent Projects
# ---------------------------------------------------------------------------

def _recent_limit() -> int:
    return max(1, int(settings.get("recent_project_limit", 15) or 15))


def load_recent_projects() -> List[str]:
    if not os.path.exists(RECENT_PROJECTS_FILE):
        return []
    try:
        with open(RECENT_PROJECTS_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
        paths = raw if isinstance(raw, list) else []
    except Exception as exc:
        log.warning(f"Failed to load recent projects list: {exc}")
        return []
    # Silently drop entries for files that no longer exist.
    return [p for p in paths if isinstance(p, str) and os.path.isfile(p)]


def _save_recent_projects(paths: List[str]) -> None:
    try:
        with open(RECENT_PROJECTS_FILE, "w", encoding="utf-8") as f:
            json.dump(paths, f, indent=2)
    except Exception as exc:
        log.warning(f"Failed to save recent projects list: {exc}")


def add_recent_project(path: str) -> List[str]:
    path = os.path.abspath(path)
    paths = load_recent_projects()
    paths = [p for p in paths if os.path.abspath(p) != path]
    paths.insert(0, path)
    paths = paths[: _recent_limit()]
    _save_recent_projects(paths)
    return paths


def clear_recent_projects() -> None:
    _save_recent_projects([])
