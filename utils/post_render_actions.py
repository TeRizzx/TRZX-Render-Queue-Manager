"""
utils/post_render_actions.py
-------------------------------
Actions triggered when the queue finishes: system power state changes,
notification sound, desktop toast, and opening the output folder.
"""

import os
import subprocess
import sys
from typing import Optional

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtMultimedia import QSoundEffect

from core.app_config import ASSETS_DIR, APP_NAME
from utils.logger import get_logger

log = get_logger("post_render")


def shutdown_computer(delay_seconds: int = 30):
    log.warning(f"System shutdown requested in {delay_seconds}s")
    subprocess.run(["shutdown", "/s", "/t", str(delay_seconds)], shell=True)


def cancel_shutdown():
    subprocess.run(["shutdown", "/a"], shell=True)


def sleep_computer():
    log.info("Sending system to sleep")
    subprocess.run(
        ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"], shell=True
    )


def hibernate_computer():
    log.info("Hibernating system")
    subprocess.run(["shutdown", "/h"], shell=True)


def play_notification_sound():
    try:
        sound_path = os.path.join(ASSETS_DIR, "success.wav")
        if os.path.exists(sound_path):
            effect = QSoundEffect()
            effect.setSource(QUrl.fromLocalFile(sound_path))
            effect.setVolume(0.8)
            effect.play()
        else:
            # Fall back to the system default beep so we never silently fail.
            import winsound
            winsound.MessageBeep(winsound.MB_ICONASTERISK)
    except Exception as exc:
        log.warning(f"Could not play notification sound: {exc}")


def show_desktop_notification(title: str = APP_NAME, message: str = "Render queue finished."):
    try:
        from win11toast import toast
        toast(title, message)
    except Exception:
        try:
            from PySide6.QtWidgets import QSystemTrayIcon
            # Handled by MainWindow's persistent tray icon instance instead;
            # this is a best-effort fallback only.
            log.info(f"Notification (fallback log): {title} - {message}")
        except Exception as exc:
            log.warning(f"Desktop notification failed: {exc}")


def open_folder(path: str):
    if path and os.path.isdir(path):
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))
    else:
        log.warning(f"Cannot open output folder, path invalid: {path}")


def run_post_render_action(action: str, output_folder: Optional[str] = None):
    """action: none | shutdown | sleep | hibernate"""
    if action == "shutdown":
        shutdown_computer()
    elif action == "sleep":
        sleep_computer()
    elif action == "hibernate":
        hibernate_computer()
    elif action != "none":
        log.warning(f"Unknown post-render action: {action}")
