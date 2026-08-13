"""
core/settings_manager.py
-------------------------
Persists application-level settings (theme, default Blender version,
post-render actions, window geometry, etc.) to JSON automatically.
"""

import json
import os
import threading
from typing import Any, Dict

from core.app_config import SETTINGS_FILE
from utils.logger import get_logger

log = get_logger("settings")

DEFAULT_SETTINGS: Dict[str, Any] = {
    "theme": "dark",
    "default_blender_path": "",
    "window_geometry": None,
    "post_render_action": "none",       # none | shutdown | sleep | hibernate
    "play_sound_on_complete": True,
    "show_desktop_notification": True,
    "open_output_on_complete": False,
    "autosave_queue": True,
    "recover_crashed_queue": True,
    "max_log_lines_console": 2000,
    "recent_project_limit": 15,
    "default_render_mode": "GLOBAL",     # GLOBAL | BLEND_FILE - used for newly added jobs
    "auto_zip_output": False,            # reserved: auto-zip completed job outputs
    "last_project_dir": "",              # last folder used in Open/Save Project dialogs
    "require_gpu_rendering": False,      # if True, refuse to start a render rather than
                                          # ever silently falling back to CPU (see
                                          # render/render_engine.py's pre-render GPU check)
}


class SettingsManager:
    """
    Thread-safe, auto-persisting key/value settings store backed by JSON.
    Safe to call from render worker threads and the UI thread alike.
    """

    def __init__(self, path: str = SETTINGS_FILE):
        self._path = path
        self._lock = threading.Lock()
        self._data: Dict[str, Any] = dict(DEFAULT_SETTINGS)
        self._load()

    def _load(self) -> None:
        if os.path.exists(self._path):
            try:
                with open(self._path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                self._data.update(loaded)
                log.info(f"Loaded settings from {self._path}")
            except Exception as exc:
                log.warning(f"Failed to load settings ({exc}); using defaults")
        else:
            self._save()

    def _save(self) -> None:
        try:
            with open(self._path, "w", encoding="utf-8") as f:
                json.dump(self._data, f, indent=2)
        except Exception as exc:
            log.error(f"Failed to save settings: {exc}")

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._data.get(key, default)

    def set(self, key: str, value: Any, persist: bool = True) -> None:
        with self._lock:
            self._data[key] = value
            if persist:
                self._save()

    def update(self, values: Dict[str, Any]) -> None:
        with self._lock:
            self._data.update(values)
            self._save()

    def all(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self._data)


# Application-wide singleton
settings = SettingsManager()
