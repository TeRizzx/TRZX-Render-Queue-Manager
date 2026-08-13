"""
core/app_config.py
-------------------
Application-wide constants, branding, and paths.
Nothing in here should require Qt to be running - keep it importable
from CLI tooling / tests as well.
"""

import os
import sys

# ---------------------------------------------------------------------------
# Branding
# ---------------------------------------------------------------------------
APP_NAME = "TRZX Render Queue Management"
APP_SUBTITLE = "Professional Blender Render Queue Manager"
APP_VERSION = "1.0.0"
ORG_NAME = "TheRizzX"
WINDOW_TITLE = APP_NAME

# Red & black premium theme palette
COLOR_BG_DARKEST = "#0b0b0d"
COLOR_BG_DARK = "#141416"
COLOR_BG_PANEL = "#1b1b1f"
COLOR_BG_ELEVATED = "#232327"
COLOR_BORDER = "#2c2c31"
COLOR_ACCENT_RED = "#e5303c"
COLOR_ACCENT_RED_HOVER = "#ff3b47"
COLOR_ACCENT_RED_DIM = "#7a1c22"
COLOR_TEXT_PRIMARY = "#f2f2f3"
COLOR_TEXT_SECONDARY = "#a3a3a8"
COLOR_TEXT_DISABLED = "#5c5c61"
COLOR_SUCCESS = "#3ddc84"
COLOR_WARNING = "#ffb020"
COLOR_ERROR = "#ff4d4d"

# ---------------------------------------------------------------------------
# Filesystem locations
# ---------------------------------------------------------------------------

def _base_dir() -> str:
    """Directory containing the app's bundled data files (handles PyInstaller).

    PyInstaller sets sys._MEIPASS when frozen:
      - --onedir builds: _MEIPASS is the same folder the .exe lives in.
      - --onefile builds: _MEIPASS is a temp folder the bundled data
        (assets/, etc. - see main.spec's `datas`) gets unpacked into at
        launch - NOT the folder the .exe itself sits in.

    The previous implementation used os.path.dirname(sys.executable)
    for both cases, which only happens to work for --onedir. Under
    --onefile it pointed at the wrong folder entirely, which is why the
    icon, logo, and splash image all silently failed to load once
    packaged as a single exe. Preferring _MEIPASS (falling back to the
    exe's folder if it's ever absent) makes this correct under either
    build mode. This is also now the ONLY place that does this
    resolution - there used to be a second, separate resource_path()
    helper (in the old resource_path.py / ui/splash_screen.py) with a
    slightly different scheme; that duplication is what let the two
    disagree. Everything else in the app should import concrete paths
    (APP_ICON_FILE, LOGO_FILE, SPLASH_FILE, ASSETS_DIR, ...) from here.
    """
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


BASE_DIR = _base_dir()
ASSETS_DIR = os.path.join(BASE_DIR, "assets")
SETTINGS_DIR = os.path.join(BASE_DIR, "settings")
LOGS_DIR = os.path.join(BASE_DIR, "logs")

os.makedirs(SETTINGS_DIR, exist_ok=True)
os.makedirs(LOGS_DIR, exist_ok=True)

SETTINGS_FILE = os.path.join(SETTINGS_DIR, "app_settings.json")
QUEUE_AUTOSAVE_FILE = os.path.join(SETTINGS_DIR, "queue_autosave.json")
BLENDER_PATHS_FILE = os.path.join(SETTINGS_DIR, "blender_installations.json")
RECENT_PROJECTS_FILE = os.path.join(SETTINGS_DIR, "recent_projects.json")

# ---------------------------------------------------------------------------
# Native project file format (.trzx)
# ---------------------------------------------------------------------------
# .trzx is TRZX Render Queue's own project format (comparable to .blend,
# .aep, .prproj) - a single JSON-based file that captures an entire queue
# "project": job list + per-job settings/status, the Global Settings panel
# state, and misc app-level project settings. This is distinct from
# QUEUE_AUTOSAVE_FILE, which is purely crash-recovery scratch data and is
# never touched by the project system.
PROJECT_FILE_EXTENSION = ".trzx"
PROJECT_FILE_FILTER = "TRZX Project (*.trzx)"
PROJECT_VERSION = "1.0"
CREATED_WITH = f"{APP_NAME} v{APP_VERSION}"

# ---------------------------------------------------------------------------
# Supported enums
# ---------------------------------------------------------------------------
SUPPORTED_ENGINES = ["CYCLES", "BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"]
ENGINE_LABELS = {
    "CYCLES": "Cycles",
    "BLENDER_EEVEE_NEXT": "Eevee",
    "BLENDER_EEVEE": "Eevee (Legacy)",
}

DEVICE_TYPES = ["CPU", "GPU", "CUDA", "OPTIX", "HIP", "ONEAPI", "METAL"]

IMAGE_FORMATS = ["PNG", "JPEG", "TIFF", "OPEN_EXR", "BMP"]
VIDEO_FORMATS = ["FFMPEG_MP4", "FFMPEG_MKV", "FFMPEG_AVI", "FFMPEG_MOV"]

DENOISER_TYPES = ["OPENIMAGEDENOISE", "OPTIX", "NONE"]

# ---------------------------------------------------------------------------
# Render Mode Selection
# ---------------------------------------------------------------------------
# GLOBAL:     TRZX overrides the .blend file's render settings using this
#             job's RenderSettings (the current/default behavior).
# BLEND_FILE: TRZX applies NO overrides at all - Blender renders exactly as
#             if the file were opened and Render Animation / Render Image
#             were pressed manually, using whatever is already saved in
#             the .blend file (engine, resolution, output path/format,
#             frame range, color management, denoising, compositor,
#             sequencer, view layers, camera, render passes, etc.)
RENDER_MODES = ["GLOBAL", "BLEND_FILE"]
RENDER_MODE_LABELS = {
    "GLOBAL": "Global Render Settings",
    "BLEND_FILE": "Blend File Render Settings",
}

MIN_SUPPORTED_BLENDER = (4, 5, 0)

APP_ICON_FILE = os.path.join(ASSETS_DIR, "icon.ico")
LOGO_FILE = os.path.join(ASSETS_DIR, "logo.png")
SPLASH_FILE = os.path.join(ASSETS_DIR, "splash.png")

# Spider Edition (cosmetic theme) art overrides. Purely additive - only
# referenced by ui/theme_manager.py's "spider" palette entry and by
# ui/splash_screen.py's theme-aware art lookup. No other module touches
# these, and every other theme continues to use SPLASH_FILE above.
SPIDER_SPLASH_FILE = os.path.join(ASSETS_DIR, "spider_splash.jpg")
SPIDER_INTERIOR_FILE = os.path.join(ASSETS_DIR, "spider_interior.jpg")

# Shown in the Render Preview panel whenever no render is active/no frame
# has been produced yet. Falls back gracefully (panel just shows a plain
# dark area with a text label) if this file is ever missing.
WAITING_PREVIEW_FILE = os.path.join(ASSETS_DIR, "waiting_to_render.png")
