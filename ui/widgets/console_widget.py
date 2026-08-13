"""
ui/widgets/console_widget.py
-------------------------------
Live console output panel - shows Blender's stdout/stderr in real time
plus internal application log records (via the QtLogEmitter). Colors
lines heuristically by keyword so errors/warnings stand out.
"""

from collections import deque

from PySide6.QtGui import QTextCharFormat, QColor, QFont
from PySide6.QtWidgets import QPlainTextEdit

from core.app_config import COLOR_ERROR, COLOR_WARNING, COLOR_SUCCESS, COLOR_TEXT_SECONDARY


class ConsoleWidget(QPlainTextEdit):
    def __init__(self, max_lines: int = 2000, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setMaximumBlockCount(max_lines)
        mono = QFont("Consolas")
        mono.setStyleHint(QFont.StyleHint.Monospace)
        mono.setPointSize(9)
        self.setFont(mono)
        self._buffer = deque(maxlen=max_lines)

    def append_line(self, text: str):
        color = COLOR_TEXT_SECONDARY
        lowered = text.lower()
        if any(k in lowered for k in ("error", "failed", "traceback", "exception")):
            color = COLOR_ERROR
        elif any(k in lowered for k in ("warn", "skipped", "stopped")):
            color = COLOR_WARNING
        elif any(k in lowered for k in ("saved:", "completed", "success")):
            color = COLOR_SUCCESS

        fmt = QTextCharFormat()
        fmt.setForeground(QColor(color))
        cursor = self.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        cursor.insertText(text + "\n", fmt)
        self.setTextCursor(cursor)
        self.ensureCursorVisible()

    def append_labeled(self, level: str, message: str):
        self.append_line(f"[{level}] {message}")
