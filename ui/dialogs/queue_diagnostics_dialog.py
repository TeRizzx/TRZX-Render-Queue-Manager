"""
ui/dialogs/queue_diagnostics_dialog.py
-----------------------------------------
The "Check Queue" results window: runs QueueDiagnosticsEngine over every
queued job, shows live progress while it works, then presents a
professional pass/warning/critical-error report per job with suggested
fixes and a queue-wide summary.

Public contract for ui/main_window.py:
    dialog = QueueDiagnosticsDialog(engine, jobs, parent)
    dialog.exec()
    dialog.summary            -> QueueDiagnosticsSummary (None if cancelled before it ran)
"""

from typing import List

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QProgressBar,
    QScrollArea, QWidget, QFrame, QSizePolicy
)

from diagnostics.diagnostics_engine import QueueDiagnosticsEngine
from diagnostics.models import DiagStatus, JobDiagnosticReport, QueueDiagnosticsSummary
from queue.render_job import RenderJob

_STATUS_KEY = {DiagStatus.PASS: "pass", DiagStatus.WARN: "warn", DiagStatus.FAIL: "fail"}


def status_badge_text(status: DiagStatus) -> str:
    return f"{status.icon}  {status.label}"


class _DiagnosticItemRow(QFrame):
    def __init__(self, item, parent=None):
        super().__init__(parent)
        self.setObjectName("diagItemRow")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(2)

        top = QHBoxLayout()
        icon = QLabel(item.status.icon)
        icon.setObjectName("diagItemIcon")
        icon.setProperty("status", _STATUS_KEY[item.status])
        icon.setFixedWidth(20)
        top.addWidget(icon)
        name = QLabel(item.name)
        name.setObjectName("diagItemName")
        top.addWidget(name)
        top.addStretch()
        cat = QLabel(item.category)
        cat.setObjectName("diagItemCategory")
        top.addWidget(cat)
        layout.addLayout(top)

        desc = QLabel(item.description)
        desc.setObjectName("jobMeta")
        desc.setWordWrap(True)
        layout.addWidget(desc)

        if item.fix:
            fix = QLabel(f"\U0001F4A1 Suggested fix: {item.fix}")
            fix.setObjectName("diagItemFix")
            fix.setWordWrap(True)
            layout.addWidget(fix)

        self.setProperty("status", _STATUS_KEY[item.status])


class _JobReportGroup(QFrame):
    def __init__(self, report: JobDiagnosticReport, parent=None):
        super().__init__(parent)
        self.setObjectName("diagJobGroup")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)

        header = QHBoxLayout()
        title = QLabel(report.file_name)
        title.setObjectName("jobTitle")
        header.addWidget(title)
        header.addStretch()
        passed, warnings, errors = report.counts()
        badge = QLabel(status_badge_text(report.overall_status))
        badge.setObjectName("diagJobBadge")
        badge.setProperty("status", _STATUS_KEY[report.overall_status])
        header.addWidget(badge)
        layout.addLayout(header)

        meta = QLabel(f"{passed} passed  \u2022  {warnings} warning(s)  \u2022  {errors} critical error(s)")
        meta.setObjectName("jobMeta")
        layout.addWidget(meta)

        for item in report.items:
            layout.addWidget(_DiagnosticItemRow(item))


class QueueDiagnosticsDialog(QDialog):
    def __init__(self, engine: QueueDiagnosticsEngine, jobs: List[RenderJob], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Queue Diagnostics")
        self.setMinimumSize(720, 640)
        self.setModal(True)

        self.engine = engine
        self.jobs = jobs
        self.summary: QueueDiagnosticsSummary = None

        self._build_ui()
        self._connect_engine()

        # Defer the actual run until after the dialog has painted once,
        # so the user sees the progress UI immediately rather than a
        # frozen dialog while the first job is checked.
        QTimer.singleShot(50, self._start)

    # ------------------------------------------------------------------
    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        title = QLabel("QUEUE DIAGNOSTICS")
        title.setObjectName("panelTitle")
        layout.addWidget(title)

        self.progress_label = QLabel("Preparing pre-flight check...")
        self.progress_label.setObjectName("jobMeta")
        layout.addWidget(self.progress_label)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, max(1, len(self.jobs)))
        self.progress_bar.setValue(0)
        layout.addWidget(self.progress_bar)

        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self.results_container = QWidget()
        self.results_layout = QVBoxLayout(self.results_container)
        self.results_layout.setSpacing(10)
        self.results_layout.addStretch()
        self.scroll_area.setWidget(self.results_container)
        layout.addWidget(self.scroll_area, stretch=1)

        # -- Summary footer --
        footer = QFrame()
        footer.setObjectName("diagSummaryFooter")
        footer_layout = QVBoxLayout(footer)
        footer_layout.setContentsMargins(14, 12, 14, 12)
        footer_layout.setSpacing(4)

        self.summary_counts_label = QLabel("Jobs Checked: 0    Passed: 0    Warnings: 0    Critical Errors: 0")
        self.summary_counts_label.setObjectName("jobMeta")
        footer_layout.addWidget(self.summary_counts_label)

        self.overall_status_label = QLabel("")
        self.overall_status_label.setObjectName("diagOverallStatus")
        footer_layout.addWidget(self.overall_status_label)

        self.overall_message_label = QLabel("")
        self.overall_message_label.setObjectName("jobMeta")
        self.overall_message_label.setWordWrap(True)
        footer_layout.addWidget(self.overall_message_label)

        layout.addWidget(footer)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self.cancel_btn = QPushButton("Cancel")
        self.cancel_btn.setObjectName("toolbarButton")
        self.cancel_btn.clicked.connect(self._on_cancel)
        btn_row.addWidget(self.cancel_btn)
        self.close_btn = QPushButton("Close")
        self.close_btn.setObjectName("accentButton")
        self.close_btn.setEnabled(False)
        self.close_btn.clicked.connect(self.accept)
        btn_row.addWidget(self.close_btn)
        layout.addLayout(btn_row)

    def _connect_engine(self):
        self.engine.progress.connect(self._on_progress)
        self.engine.job_checked.connect(self._on_job_checked)
        self.engine.finished.connect(self._on_finished)

    # ------------------------------------------------------------------
    def _start(self):
        if not self.jobs:
            self.progress_label.setText("No queued jobs to check.")
            self.close_btn.setEnabled(True)
            self.cancel_btn.setEnabled(False)
            return
        self.engine.run(self.jobs)

    def _on_cancel(self):
        self.engine.cancel()
        self.cancel_btn.setEnabled(False)
        self.progress_label.setText("Cancelling...")

    def _on_progress(self, current: int, total: int, file_name: str):
        self.progress_bar.setMaximum(max(1, total))
        self.progress_bar.setValue(current - 1)
        self.progress_label.setText(f"Checking job {current}/{total}: {file_name}")
        self.repaint()

    def _on_job_checked(self, report: JobDiagnosticReport):
        self.progress_bar.setValue(self.progress_bar.value() + 1)
        group = _JobReportGroup(report)
        # Insert before the trailing stretch.
        self.results_layout.insertWidget(self.results_layout.count() - 1, group)

    def _on_finished(self, summary: QueueDiagnosticsSummary):
        self.summary = summary
        self.cancel_btn.setEnabled(False)
        self.close_btn.setEnabled(True)

        if summary.cancelled:
            self.progress_label.setText("Diagnostics cancelled.")
            self.overall_status_label.setText("\u2716 Queue Not Ready")
            self.overall_status_label.setProperty("status", "fail")
            self.overall_message_label.setText("Run Queue Diagnostics again before rendering.")
        else:
            self.progress_label.setText("Diagnostics complete.")
            self.summary_counts_label.setText(
                f"Jobs Checked: {summary.jobs_checked}    "
                f"Passed: {summary.total_passed}    "
                f"Warnings: {summary.total_warnings}    "
                f"Critical Errors: {summary.total_errors}"
            )
            if summary.ready_to_render:
                if summary.total_warnings:
                    self.overall_status_label.setText("\u2714 Ready to Render")
                    self.overall_status_label.setProperty("status", "warn")
                    self.overall_message_label.setText("Warnings detected. Rendering can continue.")
                else:
                    self.overall_status_label.setText("\u2714 Ready to Render")
                    self.overall_status_label.setProperty("status", "pass")
                    self.overall_message_label.setText("All checks passed. The queue is ready to render.")
            else:
                self.overall_status_label.setText("\u2716 Queue Not Ready")
                self.overall_status_label.setProperty("status", "fail")
                self.overall_message_label.setText("Resolve all critical issues before rendering.")

        self.overall_status_label.style().unpolish(self.overall_status_label)
        self.overall_status_label.style().polish(self.overall_status_label)

    def reject(self):
        # Treat closing (Esc / titlebar X) mid-run the same as Cancel so
        # the engine doesn't keep running against a destroyed dialog.
        if self.close_btn.isEnabled():
            super().reject()
        else:
            self.engine.cancel()
            super().reject()
