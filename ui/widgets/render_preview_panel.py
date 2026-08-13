"""
ui/widgets/render_preview_panel.py
------------------------------------
Right-panel "RENDER PREVIEW" view (sits next to Global Settings, behind
the segmented switch in ui/widgets/right_panel.py).

Behavior:
- No render active / no frame produced yet -> shows the bundled
  "Waiting to Render" placeholder image, scaled proportionally,
  centered, never stretched or distorted. No error of any kind is ever
  shown here for the "nothing is rendering" state - that is expected,
  not a failure.
- A render starts producing frames -> as each frame is saved to disk,
  the preview crossfades to it and keeps updating live.
- Rendering finishes -> the last rendered frame stays on screen (it is
  simply the most recent successful image; there is nothing to "finish"
  transitioning away from).
- The queue goes idle and the user explicitly clicks "Clear Preview" ->
  crossfades back to the placeholder. Clearing is only offered while
  idle; it's disabled while a render is actively running so a live
  preview can never be yanked away by accident.

Nothing in here raises dialogs or inline error text for missing/broken
frame files - a bad or not-yet-flushed image on disk just means the
current pixmap is left alone until the next good one arrives.
"""

import os

from PySide6.QtCore import Qt, QPropertyAnimation, QEasingCurve
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QFrame, QLabel, QPushButton,
    QGraphicsOpacityEffect, QSizePolicy,
)

from core.app_config import WAITING_PREVIEW_FILE


class RenderPreviewPanel(QWidget):
    """Scaled/centered preview area with placeholder <-> live-frame crossfades."""

    FADE_MS = 160

    def __init__(self, parent=None):
        super().__init__(parent)

        self._placeholder_pixmap: QPixmap | None = None
        if os.path.exists(WAITING_PREVIEW_FILE):
            pm = QPixmap(WAITING_PREVIEW_FILE)
            if not pm.isNull():
                self._placeholder_pixmap = pm

        self._current_source_pixmap: QPixmap | None = self._placeholder_pixmap
        self._is_rendering = False
        self._has_live_frame = False

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 10, 14, 10)
        root.setSpacing(8)

        # -- status row (small caption above the image area) -----------
        status_row = QHBoxLayout()
        self.status_label = QLabel("Waiting to Render")
        self.status_label.setObjectName("previewStatusLabel")
        self.status_label.setProperty("state", "idle")
        status_row.addWidget(self.status_label)
        status_row.addStretch()

        self.clear_btn = QPushButton("Clear Preview")
        self.clear_btn.setObjectName("clearPreviewBtn")
        self.clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_btn.clicked.connect(self.clear_preview)
        self.clear_btn.setEnabled(False)
        status_row.addWidget(self.clear_btn)
        root.addLayout(status_row)

        # -- image area ---------------------------------------------------
        self.preview_area = QFrame()
        self.preview_area.setObjectName("previewArea")
        self.preview_area.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        area_layout = QVBoxLayout(self.preview_area)
        area_layout.setContentsMargins(0, 0, 0, 0)

        self.image_label = QLabel()
        self.image_label.setObjectName("previewImageLabel")
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.image_label.setMinimumSize(1, 1)  # allow shrinking so scaling can recompute freely
        area_layout.addWidget(self.image_label)

        self._opacity_effect = QGraphicsOpacityEffect(self.image_label)
        self._opacity_effect.setOpacity(1.0)
        self.image_label.setGraphicsEffect(self._opacity_effect)

        root.addWidget(self.preview_area, stretch=1)

        self._fade_anim: QPropertyAnimation | None = None
        self._pending_pixmap: QPixmap | None = None

        self._render_scaled_pixmap()

    # ------------------------------------------------------------------
    # Public state transitions
    # ------------------------------------------------------------------
    def render_started(self):
        """Called as soon as a job in the queue moves to RENDERING."""
        self._is_rendering = True
        self.clear_btn.setEnabled(False)
        self.status_label.setText("Rendering\u2026")
        self.status_label.setProperty("state", "live")
        self._refresh_status_style()

    def show_frame(self, filepath: str):
        """Called every time a frame is saved to disk during a render."""
        if not filepath or not os.path.exists(filepath):
            return  # never error out - just skip this update
        pixmap = QPixmap(filepath)
        if pixmap.isNull():
            return  # file may still be mid-write; wait for the next one
        self._has_live_frame = True
        self.status_label.setText("Live Render Preview")
        self.status_label.setProperty("state", "live")
        self._refresh_status_style()
        self._crossfade_to(pixmap)

    def render_finished(self, all_jobs_idle: bool):
        """Called when a job finishes/stops/fails and no other job is rendering."""
        self._is_rendering = False
        if all_jobs_idle:
            self.clear_btn.setEnabled(self._has_live_frame)
            if self._has_live_frame:
                self.status_label.setText("Last Rendered Frame")
                self.status_label.setProperty("state", "completed")
            else:
                self.status_label.setText("Waiting to Render")
                self.status_label.setProperty("state", "idle")
            self._refresh_status_style()

    def clear_preview(self):
        """User-triggered return to the placeholder. No-op while rendering."""
        if self._is_rendering:
            return
        self._has_live_frame = False
        self.clear_btn.setEnabled(False)
        self.status_label.setText("Waiting to Render")
        self.status_label.setProperty("state", "idle")
        self._refresh_status_style()
        if self._placeholder_pixmap is not None:
            self._crossfade_to(self._placeholder_pixmap)

    # ------------------------------------------------------------------
    # Crossfade + scaling
    # ------------------------------------------------------------------
    def _refresh_status_style(self):
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)

    def _crossfade_to(self, pixmap: QPixmap):
        self._pending_pixmap = pixmap
        if self._fade_anim is not None:
            self._fade_anim.stop()

        fade_out = QPropertyAnimation(self._opacity_effect, b"opacity", self)
        fade_out.setDuration(self.FADE_MS)
        fade_out.setStartValue(self._opacity_effect.opacity())
        fade_out.setEndValue(0.0)
        fade_out.setEasingCurve(QEasingCurve.Type.InOutQuad)
        fade_out.finished.connect(self._swap_and_fade_in)
        self._fade_anim = fade_out
        fade_out.start()

    def _swap_and_fade_in(self):
        if self._pending_pixmap is not None:
            self._current_source_pixmap = self._pending_pixmap
            self._pending_pixmap = None
        self._render_scaled_pixmap()

        fade_in = QPropertyAnimation(self._opacity_effect, b"opacity", self)
        fade_in.setDuration(self.FADE_MS)
        fade_in.setStartValue(0.0)
        fade_in.setEndValue(1.0)
        fade_in.setEasingCurve(QEasingCurve.Type.InOutQuad)
        self._fade_anim = fade_in
        fade_in.start()

    def _render_scaled_pixmap(self):
        """Scale the current source pixmap to fit the label, preserving
        aspect ratio, never upscaling past native size in a way that
        distorts, and centering via the label's own AlignCenter."""
        if self._current_source_pixmap is None or self._current_source_pixmap.isNull():
            self.image_label.setText("")
            self.image_label.setPixmap(QPixmap())
            return
        target = self.image_label.size()
        if target.width() <= 1 or target.height() <= 1:
            return
        scaled = self._current_source_pixmap.scaled(
            target,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.image_label.setPixmap(scaled)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._render_scaled_pixmap()
