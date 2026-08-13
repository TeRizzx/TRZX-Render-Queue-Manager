"""
core/file_association.py
---------------------------
Best-effort Windows file association for .trzx project files, so
double-clicking a .trzx in Explorer (or "Open With > TRZX Render
Queue") launches the app with that project loaded.

Registers under HKEY_CURRENT_USER (no admin rights required, unlike
HKEY_CLASSES_ROOT/HKEY_LOCAL_MACHINE). This is a NOTE-only feature -
failures here should never block application startup, so every public
entry point swallows and logs its own exceptions.
"""

import sys

import winreg  # NOTE: Windows-only application; only imported on Windows.

from core.app_config import APP_NAME, APP_ICON_FILE, PROJECT_FILE_EXTENSION
from utils.logger import get_logger

log = get_logger("file_association")

_PROG_ID = "TRZXRenderQueue.Project"


def _launch_command() -> str:
    """Builds the command line Explorer should use to open a .trzx file.

    Frozen (PyInstaller) build: sys.executable *is* TRZX.exe, so we call
    it directly with the file path.
    Running from source: sys.executable is the Python interpreter, so we
    also need to pass main.py's path as the first argument.
    """
    exe = sys.executable
    if getattr(sys, "frozen", False):
        return f'"{exe}" "%1"'
    import os
    main_py = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main.py")
    return f'"{exe}" "{main_py}" "%1"'


def register_trzx_file_association() -> bool:
    """Associates .trzx with this app for the current Windows user.
    Safe to call on every startup - it's cheap and idempotent.
    Returns True on success, False otherwise (never raises).
    """
    if sys.platform != "win32":
        return False
    try:
        command = _launch_command()

        # HKCU\Software\Classes\.trzx -> ProgID
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER,
                               rf"Software\Classes\{PROJECT_FILE_EXTENSION}") as ext_key:
            winreg.SetValueEx(ext_key, "", 0, winreg.REG_SZ, _PROG_ID)

        # HKCU\Software\Classes\TRZXRenderQueue.Project
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER,
                               rf"Software\Classes\{_PROG_ID}") as prog_key:
            winreg.SetValueEx(prog_key, "", 0, winreg.REG_SZ, f"{APP_NAME} Project")

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER,
                               rf"Software\Classes\{_PROG_ID}\DefaultIcon") as icon_key:
            winreg.SetValueEx(icon_key, "", 0, winreg.REG_SZ, APP_ICON_FILE)

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER,
                               rf"Software\Classes\{_PROG_ID}\shell\open\command") as cmd_key:
            winreg.SetValueEx(cmd_key, "", 0, winreg.REG_SZ, command)

        log.info("Registered .trzx file association for the current user.")
        return True
    except Exception as exc:
        log.debug(f"Could not register .trzx file association (non-fatal): {exc}")
        return False
