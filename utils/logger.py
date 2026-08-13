"""
utils/logger.py
----------------
Centralized logging configuration for TRZX Render Queue Management.

Provides a single, rotating log file under /logs plus a Qt-friendly
signal-emitting handler so the Live Console widget in the UI can display
log records in real time.
"""

import logging
import logging.handlers
import os
import sys
from datetime import datetime

from PySide6.QtCore import QObject, Signal

LOG_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs")
os.makedirs(LOG_DIR, exist_ok=True)


class QtLogEmitter(QObject):
    """Bridges Python logging records into the Qt event loop as signals."""
    new_record = Signal(str, str)  # (level_name, formatted_message)


class QtLogHandler(logging.Handler):
    """A logging.Handler that forwards records to a QtLogEmitter."""

    def __init__(self, emitter: QtLogEmitter):
        super().__init__()
        self.emitter = emitter

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
            self.emitter.new_record.emit(record.levelname, msg)
        except Exception:
            # Logging must never crash the app.
            pass


def setup_logging(app_name: str = "TRZX") -> QtLogEmitter:
    """
    Configures the root 'trzx' logger with:
      - rotating file handler (logs/trzx.log, 5 files x 2MB)
      - console (stdout) handler
      - Qt signal handler for live UI console output

    Returns the QtLogEmitter so UI widgets can subscribe to new_record.
    """
    logger = logging.getLogger("trzx")
    logger.setLevel(logging.DEBUG)
    logger.propagate = False

    if logger.handlers:
        # Already configured (e.g. re-entrant import) - just return existing emitter.
        for h in logger.handlers:
            if isinstance(h, QtLogHandler):
                return h.emitter

    fmt = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    log_path = os.path.join(LOG_DIR, "trzx.log")
    file_handler = logging.handlers.RotatingFileHandler(
        log_path, maxBytes=2 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    file_handler.setFormatter(fmt)
    file_handler.setLevel(logging.DEBUG)

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(fmt)
    console_handler.setLevel(logging.INFO)

    emitter = QtLogEmitter()
    qt_handler = QtLogHandler(emitter)
    qt_handler.setFormatter(logging.Formatter("%(asctime)s | %(message)s", datefmt="%H:%M:%S"))
    qt_handler.setLevel(logging.DEBUG)

    logger.addHandler(file_handler)
    logger.addHandler(console_handler)
    logger.addHandler(qt_handler)

    logger.info("=" * 60)
    logger.info(f"{app_name} logging initialized at {datetime.now().isoformat()}")
    logger.info("=" * 60)

    return emitter


def get_logger(module_name: str = "trzx") -> logging.Logger:
    """Convenience accessor used throughout the codebase."""
    return logging.getLogger(module_name if module_name.startswith("trzx") else f"trzx.{module_name}")
