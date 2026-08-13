"""
ui/widgets/queue_table.py
----------------------------
The central Queue Manager list: shows every queued job as a premium
"job card" (thumbnail, file name, engine/device/samples chips, status
badge, progress bar, ETA, output path, and per-card actions). Supports
drag-and-drop reordering and drag-and-drop of new .blend files from
Windows Explorer.

Public API is unchanged from the previous table-based implementation so
ui/main_window.py doesn't need to know the difference:
    refresh(jobs), update_job_row(job), selected_job_id()
    signals: files_dropped(list[str]), job_selected(str),
             edit_requested(str), delete_requested(str), reorder_requested(str, int)
"""

import os
from typing import Optional

from PySide6.QtCore import Qt, Signal, QSize
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QPixmap
from PySide6.QtWidgets import (
    QListWidget, QListWidgetItem, QAbstractItemView, QWidget, QHBoxLayout,
    QVBoxLayout, QLabel, QProgressBar, QPushButton, QSizePolicy, QFrame
)

from queue.render_job import RenderJob, JobStatus
from core.app_config import ENGINE_LABELS
from utils.thumbnail_provider import extract_thumbnail
from ui.widgets.comic_button import ComicPushButton

STATUS_KEY = {
    JobStatus.QUEUED: "queued",
    JobStatus.RENDERING: "rendering",
    JobStatus.PAUSED: "paused",
    JobStatus.COMPLETED: "completed",
    JobStatus.FAILED: "failed",
    JobStatus.SKIPPED: "stopped",
    JobStatus.STOPPED: "stopped",
}


def _format_seconds(seconds: Optional[float]) -> str:
    if seconds is None:
        return "--:--"
    seconds = int(max(0, seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


class _JobCard(QFrame):
    """A single render-queue row rendered as a rounded card."""

    def __init__(self, job: RenderJob, order: int, owner: "QueueTable", parent=None):
        super().__init__(parent)
        self.job_id = job.job_id
        self.owner = owner
        self.setObjectName("jobCard")
        self.setProperty("selected", "false")
        self.setProperty("active", "false")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        root = QHBoxLayout(self)
        root.setContentsMargins(10, 10, 12, 10)
        root.setSpacing(12)

        # Order badge
        self.order_label = QLabel(str(order))
        self.order_label.setObjectName("jobOrderBadge")
        self.order_label.setFixedSize(26, 26)
        self.order_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(self.order_label)

        # Thumbnail
        self.thumb_label = QLabel()
        self.thumb_label.setObjectName("jobThumb")
        self.thumb_label.setFixedSize(76, 52)
        self.thumb_label.setScaledContents(True)
        self.thumb_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        try:
            icon_path = extract_thumbnail(job.blend_path)
            pix = QPixmap(icon_path)
            if not pix.isNull():
                self.thumb_label.setPixmap(pix)
        except Exception:
            pass
        root.addWidget(self.thumb_label)

        # Middle info column
        info_col = QVBoxLayout()
        info_col.setSpacing(4)

        title_row = QHBoxLayout()
        self.title_label = QLabel(job.file_name)
        self.title_label.setObjectName("jobTitle")
        self.title_label.setToolTip(job.blend_path)
        title_row.addWidget(self.title_label)
        title_row.addStretch()
        self.mode_badge = QLabel()
        self.mode_badge.setObjectName("sourceBadge")
        title_row.addWidget(self.mode_badge)
        self.diag_badge = QLabel("\u2014")
        self.diag_badge.setObjectName("diagStatusBadge")
        self.diag_badge.setToolTip("Not yet checked - run Queue Diagnostics.")
        self.diag_badge.setProperty("status", "none")
        title_row.addWidget(self.diag_badge)
        self.status_badge = QLabel()
        self.status_badge.setObjectName("statusBadge")
        title_row.addWidget(self.status_badge)
        info_col.addLayout(title_row)

        self.meta_label = QLabel()
        self.meta_label.setObjectName("jobMeta")
        info_col.addWidget(self.meta_label)

        self.path_label = QLabel()
        self.path_label.setObjectName("jobPath")
        info_col.addWidget(self.path_label)

        progress_row = QHBoxLayout()
        progress_row.setSpacing(8)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFixedHeight(14)
        progress_row.addWidget(self.progress_bar, stretch=1)
        self.time_label = QLabel()
        self.time_label.setObjectName("jobTimeLabel")
        progress_row.addWidget(self.time_label)
        info_col.addLayout(progress_row)

        root.addLayout(info_col, stretch=1)

        # Action buttons
        actions_col = QVBoxLayout()
        actions_col.setSpacing(6)
        self.settings_btn = ComicPushButton("\u2699")   # gear
        self.settings_btn.setObjectName("cardIconButton")
        self.settings_btn.setFixedSize(28, 28)
        self.settings_btn.setToolTip("Job Settings")
        self.settings_btn.clicked.connect(lambda: owner.edit_requested.emit(self.job_id))

        self.delete_btn = ComicPushButton("\U0001F5D1")  # trash
        self.delete_btn.setObjectName("cardIconButton")
        self.delete_btn.setFixedSize(28, 28)
        self.delete_btn.setToolTip("Remove from Queue")
        self.delete_btn.clicked.connect(lambda: owner.delete_requested.emit(self.job_id))

        actions_row = QHBoxLayout()
        actions_row.setSpacing(6)
        actions_row.addWidget(self.settings_btn)
        actions_row.addWidget(self.delete_btn)
        actions_col.addLayout(actions_row)
        actions_col.addStretch()
        root.addLayout(actions_col)

        self.update_job(job)

    def set_diagnostic(self, status_key: str, text: str, tooltip: str):
        self.diag_badge.setText(text)
        self.diag_badge.setToolTip(tooltip)
        self.diag_badge.setProperty("status", status_key)
        self.diag_badge.style().unpolish(self.diag_badge)
        self.diag_badge.style().polish(self.diag_badge)

    def update_job(self, job: RenderJob):
        engine_label = ENGINE_LABELS.get(job.settings.engine, job.settings.engine)
        if job.settings.uses_blend_file_settings():
            self.meta_label.setText(
                f"{job.blender_version}   \u2022   Using the .blend file's own render settings"
            )
        else:
            self.meta_label.setText(
                f"{job.blender_version}   \u2022   {engine_label}   \u2022   {job.settings.device}   \u2022   "
                f"{job.settings.render_samples} Samples   \u2022   "
                f"{job.settings.resolution_x}x{job.settings.resolution_y} ({job.settings.resolution_percentage}%)"
            )
        folder = job.settings.output_folder or os.path.dirname(job.blend_path)
        self.path_label.setText(folder)

        if job.settings.uses_blend_file_settings():
            self.mode_badge.setText("\U0001F4C4 Blend File Settings")
            self.mode_badge.setToolTip(
                "TRZX applies no overrides for this job - Blender renders using "
                "the settings already saved inside the .blend file."
            )
        else:
            self.mode_badge.setText("\U0001F310 Global Settings")
            self.mode_badge.setToolTip(
                "TRZX overrides this job's render settings with the application's "
                "Global Render Settings / this job's own configured settings."
            )

        status_key = STATUS_KEY.get(job.status, "queued")
        self.status_badge.setText(job.status.value.upper())
        self.status_badge.setProperty("status", status_key)
        self.status_badge.style().unpolish(self.status_badge)
        self.status_badge.style().polish(self.status_badge)
        if job.error_message and job.status == JobStatus.FAILED:
            self.status_badge.setToolTip(job.error_message)
        else:
            self.status_badge.setToolTip("")

        if job.status == JobStatus.RENDERING and job.settings.uses_blend_file_settings() and not job.total_frames:
            # True total frame count is unknown until Blender reports it -
            # show a busy/indeterminate bar instead of a misleading 0%.
            self.progress_bar.setRange(0, 0)
        else:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(int(job.progress_percent))

        is_active = job.status == JobStatus.RENDERING
        self.setProperty("active", "true" if is_active else "false")
        self.style().unpolish(self)
        self.style().polish(self)

        if job.status == JobStatus.RENDERING:
            eta = job.eta_seconds
            if job.total_frames:
                frames = f"{job.current_frame}/{job.total_frames}"
            else:
                frames = f"{job.current_frame}" if job.current_frame else "starting..."
            eta_text = _format_seconds(eta) if job.total_frames else "unknown (blend file mode)"
            self.time_label.setText(f"Frame {frames}  \u2022  ETA {eta_text}")
        elif job.status == JobStatus.COMPLETED:
            self.time_label.setText(f"Done in {_format_seconds(job.elapsed_seconds)}")
        elif job.status == JobStatus.FAILED:
            self.time_label.setText("Failed")
        else:
            if job.settings.uses_blend_file_settings():
                self.time_label.setText("Frame range from .blend file")
            else:
                frames_total = (job.settings.frame_end - job.settings.frame_start + 1) \
                    if job.settings.render_animation else 1
                self.time_label.setText(f"{frames_total} frame(s) queued")

        self.settings_btn.setEnabled(job.status != JobStatus.RENDERING)
        self.delete_btn.setEnabled(job.status != JobStatus.RENDERING)

    def set_selected(self, selected: bool):
        self.setProperty("selected", "true" if selected else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, event):
        self.owner.select_job(self.job_id)
        super().mousePressEvent(event)


class QueueTable(QListWidget):
    files_dropped = Signal(list)          # list[str] of .blend paths
    project_dropped = Signal(str)         # path to a dropped .trzx project file
    reorder_requested = Signal(str, int)  # job_id, new_index
    job_selected = Signal(str)            # job_id
    edit_requested = Signal(str)          # job_id -> open per-job settings
    delete_requested = Signal(str)        # job_id -> remove from queue

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("jobList")
        self.setAcceptDrops(True)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setSpacing(6)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setUniformItemSizes(False)

        self._cards = {}          # job_id -> _JobCard
        self._selected_job_id = None
        self._diag_status = {}    # job_id -> (status_key, text, tooltip), survives refresh()
        self.model().rowsMoved.connect(self._on_rows_moved)

    # ------------------------------------------------------------------
    # Drag & drop of files FROM Explorer
    # ------------------------------------------------------------------
    def dragEnterEvent(self, event: QDragEnterEvent):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event: QDropEvent):
        if event.mimeData().hasUrls():
            paths = [u.toLocalFile() for u in event.mimeData().urls()]
            trzx_files = [p for p in paths if p.lower().endswith(".trzx")]
            if trzx_files:
                # Dropping a .trzx project opens it (replacing the queue),
                # so it takes priority over any .blend files in the same
                # drop rather than being silently ignored.
                self.project_dropped.emit(trzx_files[0])
            else:
                blend_files = [p for p in paths if p.lower().endswith(".blend")]
                if blend_files:
                    self.files_dropped.emit(blend_files)
            event.acceptProposedAction()
        else:
            super().dropEvent(event)

    def _on_rows_moved(self, *_args):
        job_id = self._selected_job_id
        if job_id is None:
            return
        for row in range(self.count()):
            item = self.item(row)
            widget = self.itemWidget(item)
            if widget and widget.job_id == job_id:
                self.reorder_requested.emit(job_id, row)
                break

    # ------------------------------------------------------------------
    # Rendering the job list
    # ------------------------------------------------------------------
    def refresh(self, jobs: list):
        prev_selected = self._selected_job_id
        self.clear()
        self._cards.clear()
        for i, job in enumerate(jobs, start=1):
            self._append_job_card(job, i)
        if prev_selected and prev_selected in self._cards:
            self.select_job(prev_selected, emit=False)

    def _append_job_card(self, job: RenderJob, order: int):
        item = QListWidgetItem(self)
        card = _JobCard(job, order, self)
        item.setSizeHint(QSize(card.sizeHint().width(), 92))
        self.addItem(item)
        self.setItemWidget(item, card)
        self._cards[job.job_id] = card
        if job.job_id in self._diag_status:
            card.set_diagnostic(*self._diag_status[job.job_id])

    def update_job_row(self, job: RenderJob):
        card = self._cards.get(job.job_id)
        if card:
            card.update_job(job)

    def select_job(self, job_id: str, emit: bool = True):
        if self._selected_job_id and self._selected_job_id in self._cards:
            self._cards[self._selected_job_id].set_selected(False)
        self._selected_job_id = job_id
        if job_id in self._cards:
            self._cards[job_id].set_selected(True)
            for row in range(self.count()):
                item = self.item(row)
                if self.itemWidget(item) is self._cards[job_id]:
                    self.setCurrentRow(row)
                    break
        if emit:
            self.job_selected.emit(job_id)

    def selected_job_id(self) -> Optional[str]:
        return self._selected_job_id

    # ------------------------------------------------------------------
    # Queue Diagnostics status badges
    # ------------------------------------------------------------------
    def set_job_diagnostic(self, job_id: str, status_key: str, text: str, tooltip: str):
        """status_key: 'pass' | 'warn' | 'fail'"""
        self._diag_status[job_id] = (status_key, text, tooltip)
        card = self._cards.get(job_id)
        if card:
            card.set_diagnostic(status_key, text, tooltip)

    def clear_diagnostics(self):
        """Resets every job's diagnostics badge back to 'not yet checked'."""
        self._diag_status.clear()
        for card in self._cards.values():
            card.set_diagnostic("none", "\u2014", "Not yet checked - run Queue Diagnostics.")
