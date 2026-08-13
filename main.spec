# -*- mode: python ; coding: utf-8 -*-
#
# TRZX Render Queue Management — production PyInstaller build spec.
#
# Produces a single, windowed (no console) Windows executable named
# "TRZX Render Queue Management.exe" with the app icon set, and bundles
# every resource folder/type the app relies on (icon, splash GIF/PNG,
# images, SVG icons, .qss themes, .json config, fonts, assets, and
# templates), auto-discovered so nothing has to be listed by hand.
#
# Build with:
#     pyinstaller main.spec
#
# from the project root (the folder that contains main.py).

import os
import glob

block_cipher = None

APP_NAME = "TRZX Render Queue Management"
PROJECT_ROOT = os.path.abspath(".")

# ---------------------------------------------------------------------------
# Resource auto-discovery
# ---------------------------------------------------------------------------
# Any of these top-level folders will be bundled whole (recursively) if they
# exist in the project. Add a folder name here if you introduce a new
# resource directory later — nothing else needs to change.
RESOURCE_DIRS = [
    "assets",       # icon.ico, splash.png, images, misc art
    "themes",       # .qss stylesheets
    "config",       # .json configuration files
    "fonts",        # .ttf / .otf font files
    "templates",    # document / render templates
    "icons",        # standalone .svg / .png icon sets, if separate from assets
    "resources",    # catch-all, if the project uses this name instead
]

# Extra safety net: also grab any of these asset-like file types anywhere
# under the project root that aren't already inside one of RESOURCE_DIRS,
# so nothing gets missed if an asset lives next to source files.
LOOSE_ASSET_EXTENSIONS = (
    "*.ico", "*.png", "*.jpg", "*.jpeg", "*.gif", "*.svg",
    "*.qss", "*.json", "*.ttf", "*.otf", "*.woff", "*.woff2",
)

# Folders we never want to walk into when doing the loose scan (build
# artifacts, VCS metadata, virtual envs, caches, etc.).
EXCLUDED_DIR_NAMES = {
    "build", "dist", "__pycache__", ".git", ".venv", "venv",
    "env", ".idea", ".vscode", "node_modules",
}


def _iter_project_files(extensions):
    """Yield every file under PROJECT_ROOT matching `extensions`,
    skipping excluded directories."""
    for root, dirs, files in os.walk(PROJECT_ROOT):
        dirs[:] = [d for d in dirs if d not in EXCLUDED_DIR_NAMES]
        for pattern in extensions:
            for match in glob.fnmatch.filter(files, pattern):
                yield os.path.join(root, match)


def collect_resource_dirs(dir_names):
    """Bundle each named top-level folder recursively, preserving its
    internal structure relative to the project root."""
    datas = []
    for dir_name in dir_names:
        dir_path = os.path.join(PROJECT_ROOT, dir_name)
        if not os.path.isdir(dir_path):
            continue
        for file_path in glob.glob(os.path.join(dir_path, "**", "*"), recursive=True):
            if os.path.isfile(file_path):
                rel_dir = os.path.relpath(os.path.dirname(file_path), PROJECT_ROOT)
                datas.append((file_path, rel_dir))
    return datas


def collect_loose_assets(already_bundled_dirs):
    """Bundle stray asset files that live outside the known resource
    folders (e.g. a splash.gif sitting next to main.py)."""
    already = {os.path.join(PROJECT_ROOT, d) for d in already_bundled_dirs}
    datas = []
    for file_path in _iter_project_files(LOOSE_ASSET_EXTENSIONS):
        if any(file_path.startswith(d + os.sep) for d in already):
            continue
        rel_dir = os.path.relpath(os.path.dirname(file_path), PROJECT_ROOT)
        datas.append((file_path, rel_dir))
    return datas


datas = []
datas += collect_resource_dirs(RESOURCE_DIRS)
datas += collect_loose_assets(RESOURCE_DIRS)

# Deduplicate (a file could theoretically be matched twice)
datas = sorted(set(datas))

# ---------------------------------------------------------------------------
# Analysis
# ---------------------------------------------------------------------------
a = Analysis(
    ['main.py'],
    pathex=[PROJECT_ROOT],
    binaries=[],
    datas=datas,
    hiddenimports=[
        # PySide6 submodules that PyInstaller's static import scan can
        # miss, needed for SVG icons / plugin loading.
        'PySide6.QtSvg',
        'PySide6.QtSvgWidgets',
        'PySide6.QtNetwork',
        'PySide6.QtXml',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
    cipher=block_cipher,
)
pyz = PYZ(a.pure, cipher=block_cipher)

# ---------------------------------------------------------------------------
# Executable
# ---------------------------------------------------------------------------
ICON_PATH = os.path.join(PROJECT_ROOT, "assets", "icon.ico")

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name=APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,               # hide the console window
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=ICON_PATH if os.path.exists(ICON_PATH) else None,
    version=None,
)
