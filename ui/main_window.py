"""
ui/main_window.py
--------------------
The main application window: branded header with live status badges,
icon sidebar navigation, a card-based render queue, an embedded Global
Render Settings panel, live console / performance tabs, and a status
bar with live system stats. Wires the QueueManager signals to the UI.

This is a UI/UX layer only - all rendering, detection, and queue logic
still lives in queue/, render/, core/, utils/ untouched.
"""

import os
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon, QPixmap, QAction, QKeySequence, QPainter, QColor
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QFrame, QLabel,
    QPushButton, QSplitter, QTabWidget, QFileDialog, QMessageBox,
    QSystemTrayIcon, QMenu, QStatusBar, QButtonGroup, QComboBox,
    QProgressBar, QScrollArea, QSizePolicy
)

from core.app_config import (
    APP_NAME, APP_SUBTITLE, APP_VERSION, WINDOW_TITLE, APP_ICON_FILE, LOGO_FILE,
    PROJECT_FILE_EXTENSION, PROJECT_FILE_FILTER,
)
from core.settings_manager import settings
from core import project_manager
from core.blender_detector import merge_and_persist, BlenderInstallation
from queue.queue_manager import QueueManager
from queue.render_job import RenderJob, JobStatus
from render.render_settings import RenderSettings
from ui.theme_manager import theme_manager
from ui.widgets.comic_button import ComicPushButton
from ui.widgets.queue_table import QueueTable
from ui.widgets.console_widget import ConsoleWidget
from ui.widgets.system_stats_widget import SystemStatsWidget
from ui.widgets.global_settings_panel import GlobalSettingsPanel
from ui.widgets.right_panel import RightPanel
from ui.dialogs.render_settings_dialog import RenderSettingsDialog
from ui.dialogs.blender_manager_dialog import BlenderManagerDialog
from ui.dialogs.app_settings_dialog import AppSettingsDialog
from ui.dialogs.queue_diagnostics_dialog import QueueDiagnosticsDialog
from ui.dialogs.mobile_companion_dialog import MobileCompanionDialog
from diagnostics.diagnostics_engine import QueueDiagnosticsEngine
from diagnostics.models import DiagStatus
from utils.system_monitor import SystemMonitor
from core.mobile_companion import PairingManager, CompanionServer, build_snapshot, build_preview_thumbnail
from utils.post_render_actions import (
    run_post_render_action, play_notification_sound, show_desktop_notification, open_folder
)
from utils.logger import get_logger, QtLogEmitter

log = get_logger("main_window")


def _format_seconds(seconds) -> str:
    if seconds is None:
        return "--:--"
    seconds = int(max(0, seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


class _InteriorBackground(QWidget):
    """
    Drop-in replacement for the plain QWidget used as centralWidget.
    Purely cosmetic: paints the active theme's optional "bg_image" (only
    Spider Edition sets one) behind all the real child widgets/layouts,
    with a dark overlay so panels/text stay readable, then falls back to
    the normal flat bg_darkest fill used by every other theme. No layout,
    widget, or signal wiring changes - it's still just centralWidget.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._bg_pixmap = None
        self._bg_darkest = "#0a0a0c"

    def set_theme_palette(self, palette: dict):
        self._bg_darkest = palette.get("bg_darkest", "#0a0a0c")
        image_path = palette.get("bg_image")
        if image_path and os.path.exists(image_path):
            self._bg_pixmap = QPixmap(image_path)
        else:
            self._bg_pixmap = None
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(self._bg_darkest))

        if self._bg_pixmap and not self._bg_pixmap.isNull():
            # "cover" scaling: expand to fill the whole client area while
            # keeping aspect ratio, then center-crop the overflow - same
            # behavior as a desktop wallpaper, never distorted, never tiled.
            scaled = self._bg_pixmap.scaled(
                self.size(),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            x = (self.width() - scaled.width()) // 2
            y = (self.height() - scaled.height()) // 2
            # Painted at ~50% opacity so it reads as ambient artwork - the
            # UI panels above (see comic overrides in theme_manager.py)
            # carry their own translucent tint on top of this, which is
            # what actually keeps text/controls readable, not a hard veil.
            painter.setOpacity(0.5)
            painter.drawPixmap(x, y, scaled)
            painter.setOpacity(1.0)

        painter.end()
        super().paintEvent(event)


class MainWindow(QMainWindow):
    def __init__(self, log_emitter: QtLogEmitter):
        super().__init__()
        self.setWindowTitle(WINDOW_TITLE)
        self.resize(1560, 940)
        if os.path.exists(APP_ICON_FILE):
            self.setWindowIcon(QIcon(APP_ICON_FILE))
        self.setAcceptDrops(True)

        # Native .trzx project state. None/False until the user opens or
        # saves a project - a brand-new, never-saved queue is "Untitled
        # Project" and isn't considered dirty until it actually changes.
        self._current_project_path = None
        self._project_dirty = False

        self.queue_manager = QueueManager()
        self.blender_installations = merge_and_persist()
        self.log_emitter = log_emitter
        self._queue_start_time = None

        # Mobile Companion (read-only mobile monitor) - server runs
        # regardless of whether a phone is ever paired; it just sits
        # idle with zero connected clients until someone pairs.
        self.companion_pairing = PairingManager()
        self.companion_server = CompanionServer(self.companion_pairing)
        self.companion_server.start()

        # Queue Diagnostics (pre-flight check) state. Start Render stays
        # locked until Check Queue has been run with no critical errors,
        # and any change to the queue/settings invalidates the result.
        self._diagnostics_valid = False
        self._diagnostics_summary = None

        self._build_menu_bar()
        self._build_ui()
        self._connect_signals()
        self._start_system_monitor()

        self.apply_theme(theme_manager.current)
        self.queue_table.refresh(self.queue_manager.jobs)
        self._update_action_states()
        self._update_header_badges()
        self._update_queue_count()
        self._update_recent_projects_menu()
        self._update_window_title()

    # ------------------------------------------------------------------
    # Menu bar / native .trzx project file management
    # ------------------------------------------------------------------
    def _build_menu_bar(self):
        menu_bar = self.menuBar()
        file_menu = menu_bar.addMenu("&File")

        new_action = QAction("&New Project", self)
        new_action.setShortcut(QKeySequence.StandardKey.New)
        new_action.triggered.connect(self.new_project)
        file_menu.addAction(new_action)

        open_action = QAction("&Open Project...", self)
        open_action.setShortcut(QKeySequence.StandardKey.Open)
        open_action.triggered.connect(self.open_project_dialog)
        file_menu.addAction(open_action)

        file_menu.addSeparator()

        save_action = QAction("&Save Project", self)
        save_action.setShortcut(QKeySequence.StandardKey.Save)
        save_action.triggered.connect(self.save_project)
        file_menu.addAction(save_action)

        save_as_action = QAction("Save Project &As...", self)
        save_as_action.setShortcut(QKeySequence("Ctrl+Shift+S"))
        save_as_action.triggered.connect(self.save_project_as)
        file_menu.addAction(save_as_action)

        file_menu.addSeparator()

        self.recent_projects_menu = file_menu.addMenu("Recent Projects")

        file_menu.addSeparator()

        exit_action = QAction("E&xit", self)
        exit_action.setShortcut(QKeySequence.StandardKey.Quit)
        exit_action.triggered.connect(self.close)
        file_menu.addAction(exit_action)

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------
    def _build_ui(self):
        central = _InteriorBackground()
        central.setObjectName("centralWidget")
        self.setCentralWidget(central)
        self._interior_background = central
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        root_layout.addWidget(self._build_header())

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        root_layout.addLayout(body, stretch=1)

        body.addWidget(self._build_sidebar())

        center_splitter = QSplitter(Qt.Orientation.Vertical)
        center_splitter.addWidget(self._build_queue_panel())
        center_splitter.addWidget(self._build_bottom_tabs())
        center_splitter.setStretchFactor(0, 3)
        center_splitter.setStretchFactor(1, 2)

        main_splitter = QSplitter(Qt.Orientation.Horizontal)
        main_splitter.addWidget(center_splitter)
        main_splitter.addWidget(self._build_right_panel())
        main_splitter.setStretchFactor(0, 3)
        main_splitter.setStretchFactor(1, 2)
        main_splitter.setSizes([980, 440])
        body.addWidget(main_splitter, stretch=1)

        self._build_status_bar()
        self._build_tray_icon()

    # -- Header -----------------------------------------------------
    def _build_header(self) -> QFrame:
        header = QFrame()
        header.setObjectName("headerBar")
        header.setFixedHeight(76)
        layout = QHBoxLayout(header)
        layout.setContentsMargins(18, 8, 18, 8)
        layout.setSpacing(14)

        # Logo / title block
        logo_col = QVBoxLayout()
        logo_col.setSpacing(0)
        logo_label = QLabel()
        if os.path.exists(LOGO_FILE):
            pix = QPixmap(LOGO_FILE).scaledToHeight(28, Qt.TransformationMode.SmoothTransformation)
            logo_label.setPixmap(pix)
            logo_col.addWidget(logo_label)
        else:
            mark = QLabel("TRZX")
            mark.setObjectName("appLogoMark")
            logo_col.addWidget(mark)
        sub = QLabel("RENDER QUEUE")
        sub.setObjectName("appSubtitle")
        logo_col.addWidget(sub)
        layout.addLayout(logo_col)

        title = QLabel(APP_NAME)
        title.setObjectName("appTitle")
        layout.addWidget(title)

        layout.addStretch()

        # Live status badges
        self.badge_blender = self._add_header_badge(layout, "\U0001F4E6", "BLENDER", "—")
        self.badge_device = self._add_header_badge(layout, "\U0001F5A5", "RENDER DEVICE", "—")
        self.badge_engine = self._add_header_badge(layout, "\u2699", "RENDER ENGINE", "—")
        self.badge_backend = self._add_header_badge(layout, "\u26A1", "COMPUTE BACKEND", "—", last=True)

        layout.addStretch()

        # Theme selector
        self.theme_selector = QComboBox()
        self.theme_selector.setObjectName("themeSelector")
        for key, label in theme_manager.available_themes():
            self.theme_selector.addItem(label, key)
        idx = self.theme_selector.findData(theme_manager.current)
        self.theme_selector.setCurrentIndex(max(0, idx))
        self.theme_selector.currentIndexChanged.connect(self._on_theme_selected)
        layout.addWidget(self.theme_selector)

        blender_mgr_btn = ComicPushButton("\U0001F4E6")
        blender_mgr_btn.setObjectName("headerIconButton")
        blender_mgr_btn.setToolTip("Manage Blender Versions")
        blender_mgr_btn.clicked.connect(self.open_blender_manager)
        layout.addWidget(blender_mgr_btn)

        companion_btn = ComicPushButton("\U0001F4F1")
        companion_btn.setObjectName("headerIconButton")
        companion_btn.setToolTip("Mobile Companion")
        companion_btn.clicked.connect(self.open_mobile_companion)
        layout.addWidget(companion_btn)

        settings_btn = ComicPushButton("\u2699")
        settings_btn.setObjectName("headerIconButton")
        settings_btn.setToolTip("Preferences")
        settings_btn.clicked.connect(self.open_app_settings)
        layout.addWidget(settings_btn)

        return header

    def _add_header_badge(self, layout: QHBoxLayout, icon: str, label: str, value: str, last: bool = False) -> QLabel:
        badge = QFrame()
        badge.setObjectName("headerBadge")
        if last:
            badge.setStyleSheet("border-right: none;")
        row = QHBoxLayout(badge)
        row.setContentsMargins(0, 0, 16, 0)
        row.setSpacing(8)

        icon_label = QLabel(icon)
        icon_label.setObjectName("badgeIcon")
        row.addWidget(icon_label)

        text_col = QVBoxLayout()
        text_col.setSpacing(0)
        title_label = QLabel(label)
        title_label.setObjectName("badgeLabel")
        value_label = QLabel(value)
        value_label.setObjectName("badgeValue")
        text_col.addWidget(title_label)
        text_col.addWidget(value_label)
        row.addLayout(text_col)

        layout.addWidget(badge)
        return value_label

    def _update_header_badges(self):
        default_install = next((i for i in self.blender_installations if i.is_default), None)
        if default_install:
            self.badge_blender.setText(default_install.version)
        elif self.blender_installations:
            self.badge_blender.setText(self.blender_installations[0].version)
        else:
            self.badge_blender.setText("Not detected")

        panel = self.global_settings_panel
        self.badge_device.setText(panel.device_combo.currentText())
        self.badge_engine.setText(panel.engine_combo.currentText())
        self.badge_backend.setText(panel.compute_backend())

    def _on_theme_selected(self, _index: int):
        theme_key = self.theme_selector.currentData()
        self.apply_theme(theme_key)

    # -- Sidebar -----------------------------------------------------
    def _build_sidebar(self) -> QFrame:
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(210)
        layout = QVBoxLayout(sidebar)
        layout.setContentsMargins(0, 12, 0, 12)
        layout.setSpacing(2)

        self.sidebar_group = QButtonGroup(self)
        self.sidebar_group.setExclusive(True)

        nav_items = [
            ("\U0001F3E0", "Dashboard", self._show_queue_view),
            ("\u2630", "Queue", self._show_queue_view),
            ("\U0001F310", "Global Settings", self._show_global_settings),
            ("\u2699", "Job Settings", self.edit_selected_settings),
            ("\U0001F4C4", "Logs", self._show_logs_tab),
            ("\U0001F4CA", "Performance", self._show_performance_tab),
            ("\U0001F4F1", "Mobile Companion", self.open_mobile_companion),
            ("\u2699", "Preferences", self.open_app_settings),
            ("\u2139", "About", self.open_about_dialog),
        ]
        self.nav_buttons = {}
        for i, (icon, text, handler) in enumerate(nav_items):
            if text == "Queue":
                row_widget = QWidget()
                row = QHBoxLayout(row_widget)
                row.setContentsMargins(0, 0, 0, 0)
                row.setSpacing(0)
                btn = QPushButton(f"  {icon}   {text}")
                btn.setObjectName("sidebarButton")
                btn.setCheckable(True)
                btn.setChecked(i == 1)
                btn.clicked.connect(handler)
                self.sidebar_group.addButton(btn)
                row.addWidget(btn, stretch=1)
                self.queue_count_badge = QLabel("0")
                self.queue_count_badge.setObjectName("sidebarBadge")
                row.addWidget(self.queue_count_badge)
                row.addSpacing(14)
                layout.addWidget(row_widget)
                self.nav_buttons[text] = btn
                continue

            btn = QPushButton(f"  {icon}   {text}")
            btn.setObjectName("sidebarButton")
            btn.setCheckable(True)
            btn.setChecked(i == 1)
            btn.clicked.connect(handler)
            self.sidebar_group.addButton(btn)
            layout.addWidget(btn)
            self.nav_buttons[text] = btn

        layout.addStretch()
        layout.addWidget(self._build_sidebar_status_card())
        return sidebar

    def _build_sidebar_status_card(self) -> QFrame:
        card = QFrame()
        card.setObjectName("sidebarStatusCard")
        margin = QVBoxLayout(card)
        margin.setContentsMargins(14, 14, 14, 14)
        margin.setSpacing(6)

        self.sidebar_status_title = QLabel("IDLE")
        self.sidebar_status_title.setObjectName("sidebarStatusTitle")
        margin.addWidget(self.sidebar_status_title)

        self.sidebar_status_percent = QLabel("0%")
        self.sidebar_status_percent.setObjectName("sidebarStatusPercent")
        margin.addWidget(self.sidebar_status_percent)

        for key, label in (("elapsed", "ELAPSED TIME"), ("remaining", "REMAINING TIME"), ("total", "TOTAL JOBS")):
            row = QHBoxLayout()
            meta = QLabel(label)
            meta.setObjectName("sidebarStatMeta")
            value = QLabel("--:--" if key != "total" else "0")
            value.setObjectName("sidebarStatValue")
            setattr(self, f"sidebar_{key}_value", value)
            row.addWidget(meta)
            row.addStretch()
            row.addWidget(value)
            margin.addLayout(row)

        cancel_btn = ComicPushButton("\u2715  CANCEL ALL")
        cancel_btn.setObjectName("outlineButton")
        cancel_btn.clicked.connect(self.stop_queue)
        margin.addWidget(cancel_btn)

        return card

    def _update_sidebar_status_card(self):
        total = len(self.queue_manager.jobs)
        completed = sum(1 for j in self.queue_manager.jobs if j.status == JobStatus.COMPLETED)
        pct = int((completed / total) * 100) if total else 0
        self.sidebar_status_percent.setText(f"{pct}%")
        self.sidebar_total_value.setText(f"{completed}/{total}" if total else "0")
        self.sidebar_status_title.setText(
            "RENDERING" if self.queue_manager.is_running and not self.queue_manager.is_paused
            else "PAUSED" if self.queue_manager.is_paused
            else "IDLE"
        )
        if self._queue_start_time and self.queue_manager.is_running:
            elapsed = time.time() - self._queue_start_time
            self.sidebar_elapsed_value.setText(_format_seconds(elapsed))
        elif not self.queue_manager.is_running:
            self.sidebar_elapsed_value.setText("--:--")

    # -- Central queue panel -----------------------------------------
    def _build_queue_panel(self) -> QFrame:
        panel = QFrame()
        panel.setObjectName("panel")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)

        header_row = QHBoxLayout()
        self.queue_title_label = QLabel("RENDER QUEUE (0)")
        self.queue_title_label.setObjectName("panelTitle")
        header_row.addWidget(self.queue_title_label)
        header_row.addStretch()
        layout.addLayout(header_row)

        layout.addWidget(self._build_primary_toolbar())
        layout.addWidget(self._build_secondary_toolbar())

        self.queue_table = QueueTable()
        layout.addWidget(self.queue_table, stretch=1)

        progress_row = QHBoxLayout()
        self.overall_progress_bar = QProgressBar()
        self.overall_progress_bar.setFormat("Overall: %v / %m jobs")
        self.overall_label = QLabel("Idle")
        progress_row.addWidget(self.overall_progress_bar, stretch=1)
        progress_row.addWidget(self.overall_label)
        layout.addLayout(progress_row)

        footer_row = QHBoxLayout()
        self.jobs_count_label = QLabel("0 Jobs in Queue")
        self.jobs_count_label.setObjectName("jobMeta")
        footer_row.addWidget(self.jobs_count_label)
        footer_row.addStretch()
        clear_btn = ComicPushButton("\U0001F5D1  Clear Completed")
        clear_btn.setObjectName("toolbarButton")
        clear_btn.clicked.connect(self.clear_completed)
        footer_row.addWidget(clear_btn)
        save_btn = ComicPushButton("\U0001F4BE  Save Queue")
        save_btn.setObjectName("toolbarButton")
        save_btn.clicked.connect(self.save_queue_dialog)
        footer_row.addWidget(save_btn)
        layout.addLayout(footer_row)

        return panel

    def _build_primary_toolbar(self) -> QFrame:
        bar = QFrame()
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)

        add_btn = ComicPushButton("+  Add Files")
        add_btn.setObjectName("toolbarButton")
        add_btn.clicked.connect(self.add_files_dialog)
        row.addWidget(add_btn)

        add_folder_btn = ComicPushButton("\U0001F4C1  Add Folder")
        add_folder_btn.setObjectName("toolbarButton")
        add_folder_btn.clicked.connect(self.add_folder_dialog)
        row.addWidget(add_folder_btn)

        del_btn = ComicPushButton("\U0001F5D1")
        del_btn.setObjectName("iconButtonDanger")
        del_btn.setToolTip("Delete Selected")
        del_btn.clicked.connect(self.delete_selected)
        row.addWidget(del_btn)

        up_btn = ComicPushButton("\u2191")
        up_btn.setObjectName("iconButton")
        up_btn.setToolTip("Move Up")
        up_btn.clicked.connect(self.move_selected_up)
        row.addWidget(up_btn)

        down_btn = ComicPushButton("\u2193")
        down_btn.setObjectName("iconButton")
        down_btn.setToolTip("Move Down")
        down_btn.clicked.connect(self.move_selected_down)
        row.addWidget(down_btn)

        row.addStretch()

        self.check_queue_btn = ComicPushButton("\u2713  CHECK QUEUE")
        self.check_queue_btn.setObjectName("outlineButton")
        self.check_queue_btn.setToolTip("Run Queue Diagnostics (pre-flight check) before rendering.")
        self.check_queue_btn.clicked.connect(self.check_queue)
        row.addWidget(self.check_queue_btn)

        self.play_btn = ComicPushButton("\u25B6  START RENDER")
        self.play_btn.setObjectName("accentButton")
        self.play_btn.setEnabled(False)
        self.play_btn.setToolTip("Run Queue Diagnostics (Check Queue) before starting the render.")
        self.play_btn.clicked.connect(self.start_queue)
        theme_manager.apply_glow(self.play_btn, radius=26, strength=180)
        row.addWidget(self.play_btn)

        return bar

    def _build_secondary_toolbar(self) -> QFrame:
        bar = QFrame()
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)

        self.pause_btn = ComicPushButton("\u23F8 Pause")
        self.pause_btn.setObjectName("toolbarButton")
        self.pause_btn.clicked.connect(self.pause_queue)
        self.resume_btn = ComicPushButton("\u23F5 Resume")
        self.resume_btn.setObjectName("toolbarButton")
        self.resume_btn.clicked.connect(self.resume_queue)
        self.stop_btn = ComicPushButton("\u23F9 Stop")
        self.stop_btn.setObjectName("toolbarButton")
        self.stop_btn.clicked.connect(self.stop_queue)
        self.skip_btn = ComicPushButton("\u23ED Skip")
        self.skip_btn.setObjectName("toolbarButton")
        self.skip_btn.clicked.connect(self.skip_current)
        self.retry_btn = ComicPushButton("\u21BB Retry Failed")
        self.retry_btn.setObjectName("toolbarButton")
        self.retry_btn.clicked.connect(self.retry_failed)

        dup_btn = ComicPushButton("\u29C9 Duplicate")
        dup_btn.setObjectName("toolbarButton")
        dup_btn.clicked.connect(self.duplicate_selected)

        settings_btn = ComicPushButton("\u2699 Job Settings")
        settings_btn.setObjectName("toolbarButton")
        settings_btn.clicked.connect(self.edit_selected_settings)

        load_btn = ComicPushButton("\U0001F4C2 Load Queue")
        load_btn.setObjectName("toolbarButton")
        load_btn.clicked.connect(self.load_queue_dialog)

        for b in (self.pause_btn, self.resume_btn, self.stop_btn, self.skip_btn,
                  self.retry_btn, dup_btn, settings_btn, load_btn):
            row.addWidget(b)
        row.addStretch()

        return bar

    # -- Right panel (segmented switch: Global Settings / Render Preview)
    def _build_right_panel(self) -> RightPanel:
        self.right_panel = RightPanel()

        # Kept as direct attributes for backward compatibility with the
        # rest of MainWindow (apply-to-all, header badges, diagnostics,
        # sidebar nav) which all talk to these panels directly.
        self.global_settings_panel = self.right_panel.global_settings_panel
        self.render_preview_panel = self.right_panel.render_preview_panel

        self.global_settings_panel.applyToAllRequested.connect(self.apply_settings_to_all)
        self.global_settings_panel.settingsChanged.connect(self._update_header_badges)
        self.global_settings_panel.settingsChanged.connect(self._invalidate_diagnostics)
        return self.right_panel

    def apply_settings_to_all(self):
        if not self.queue_manager.jobs:
            QMessageBox.information(self, "No Jobs", "There are no jobs in the queue to apply settings to.")
            return
        new_settings = self.global_settings_panel.get_settings()
        skipped_blend_file = 0
        applied = 0
        for job in self.queue_manager.jobs:
            if job.status == JobStatus.RENDERING:
                continue
            if job.settings.uses_blend_file_settings():
                # Jobs explicitly set to "Use Blend File Render Settings"
                # are left alone - that's the whole point of the mode.
                skipped_blend_file += 1
                continue
            job.settings = new_settings.clone()
            job.settings.render_mode = "GLOBAL"
            applied += 1
        self.queue_manager.jobs_changed.emit()
        if skipped_blend_file:
            self.status_message_label.setText(
                f"Global render settings applied to {applied} job(s) "
                f"({skipped_blend_file} using Blend File Settings were left unchanged)"
            )
        else:
            self.status_message_label.setText("Global render settings applied to all queued jobs")

    # -- Bottom tabs (Logs / Performance) ------------------------------
    def _build_bottom_tabs(self) -> QTabWidget:
        self.bottom_tabs = QTabWidget()

        self.console_widget = ConsoleWidget()
        self.bottom_tabs.addTab(self.console_widget, "Logs")

        perf_panel = QWidget()
        perf_layout = QVBoxLayout(perf_panel)
        perf_layout.setContentsMargins(16, 16, 16, 16)
        perf_title = QLabel("SYSTEM PERFORMANCE")
        perf_title.setObjectName("panelTitle")
        perf_layout.addWidget(perf_title)
        self.perf_stats_widget = SystemStatsWidget()
        perf_layout.addWidget(self.perf_stats_widget)
        self.stats_label = QLabel("No render statistics yet.")
        self.stats_label.setObjectName("jobMeta")
        self.stats_label.setWordWrap(True)
        perf_layout.addWidget(self.stats_label)
        perf_layout.addStretch()
        self.bottom_tabs.addTab(perf_panel, "Performance")

        return self.bottom_tabs

    def _show_logs_tab(self):
        self.bottom_tabs.setCurrentIndex(0)

    def _show_performance_tab(self):
        self.bottom_tabs.setCurrentIndex(1)

    def _show_global_settings(self):
        self.right_panel.global_settings_tab.click()
        self.global_settings_panel.tabs.setCurrentIndex(0)

    # -- Status bar -----------------------------------------------------
    def _build_status_bar(self):
        status = QStatusBar()
        self.setStatusBar(status)

        left = QWidget()
        left_row = QHBoxLayout(left)
        left_row.setContentsMargins(4, 0, 4, 0)
        left_row.setSpacing(14)

        self.status_message_label = QLabel("Ready")
        self.status_message_label.setObjectName("statusChipValue")
        left_row.addWidget(self.status_message_label)

        left_row.addWidget(self._status_chip("Elapsed", "elapsed_chip"))
        left_row.addWidget(self._status_chip("Remaining", "remaining_chip"))
        status.addWidget(left, stretch=1)

        right = QWidget()
        right_row = QHBoxLayout(right)
        right_row.setContentsMargins(4, 0, 4, 0)
        right_row.setSpacing(14)
        self.system_stats_widget = SystemStatsWidget()
        right_row.addWidget(self.system_stats_widget)

        blender_lbl = QLabel()
        blender_lbl.setObjectName("statusChipLabel")
        default_install = next((i for i in self.blender_installations if i.is_default), None)
        blender_lbl.setText(f"Blender {default_install.version if default_install else '—'}")
        right_row.addWidget(blender_lbl)

        version_lbl = QLabel(f"v{APP_VERSION}")
        version_lbl.setObjectName("statusChipLabel")
        right_row.addWidget(version_lbl)

        status.addPermanentWidget(right)

    def _status_chip(self, label: str, attr_name: str) -> QWidget:
        chip = QWidget()
        row = QHBoxLayout(chip)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        lbl = QLabel(f"{label}:")
        lbl.setObjectName("statusChipLabel")
        val = QLabel("--:--")
        val.setObjectName("statusChipValue")
        setattr(self, attr_name, val)
        row.addWidget(lbl)
        row.addWidget(val)
        return chip

    def _build_tray_icon(self):
        self.tray_icon = QSystemTrayIcon(self)
        if os.path.exists(APP_ICON_FILE):
            self.tray_icon.setIcon(QIcon(APP_ICON_FILE))
        menu = QMenu()
        show_action = menu.addAction("Show TRZX Render Queue")
        show_action.triggered.connect(self.showNormal)
        quit_action = menu.addAction("Quit")
        quit_action.triggered.connect(self.close)
        self.tray_icon.setContextMenu(menu)
        self.tray_icon.setToolTip(APP_NAME)
        self.tray_icon.show()

    # ------------------------------------------------------------------
    # Signal wiring
    # ------------------------------------------------------------------
    def _connect_signals(self):
        qm = self.queue_manager
        qm.jobs_changed.connect(self._on_jobs_changed)
        qm.job_status_changed.connect(self._on_job_status_changed)
        qm.job_progress.connect(self._on_job_progress)
        qm.job_sample_progress.connect(self._on_job_sample_progress)
        qm.job_log_line.connect(lambda jid, line: self.console_widget.append_line(line))
        qm.overall_progress.connect(self._on_overall_progress)
        qm.queue_finished.connect(self._on_queue_finished)
        qm.job_device_fallback.connect(self._on_job_device_fallback)

        # Render Preview panel (right-side segmented switch view) - lives
        # on real queue signals only, independent of the Mobile Companion
        # broadcast below, so the preview updates even with no phone
        # ever paired.
        qm.job_status_changed.connect(self._on_render_preview_status_changed)
        qm.job_frame_saved.connect(lambda jid, path: self.render_preview_panel.show_frame(path))

        # Mobile Companion - push a fresh snapshot to any paired phones
        # whenever anything queue-relevant changes. This never reads
        # anything back from the mobile app beyond ping/pair.
        qm.jobs_changed.connect(self._push_companion_snapshot)
        qm.job_status_changed.connect(self._on_companion_job_status_changed)
        qm.job_progress.connect(lambda *_a: self._push_companion_snapshot())
        qm.overall_progress.connect(lambda *_a: self._push_companion_snapshot())
        qm.queue_finished.connect(self._on_companion_queue_finished)
        qm.job_frame_saved.connect(self._on_companion_frame_saved)

        self.queue_table.files_dropped.connect(self.add_files)
        self.queue_table.project_dropped.connect(self._on_project_dropped)
        self.queue_table.job_selected.connect(lambda _jid: None)
        self.queue_table.edit_requested.connect(self.edit_job_settings)
        self.queue_table.delete_requested.connect(self.queue_manager.remove_job)
        self.queue_table.reorder_requested.connect(self.queue_manager.move_job)

        self.log_emitter.new_record.connect(self.console_widget.append_labeled)

        theme_manager.themeChanged.connect(self._on_theme_changed_externally)

        # Native .trzx project dirty-tracking: anything that changes what
        # would be written out by File > Save Project marks the project
        # as having unsaved changes (reflected in the window title).
        qm.jobs_changed.connect(self._mark_project_dirty)
        qm.job_status_changed.connect(self._mark_project_dirty)
        self.global_settings_panel.settingsChanged.connect(self._mark_project_dirty)

    def _on_project_dropped(self, path: str):
        if self._confirm_discard_changes():
            self.open_project(path)

    def _start_system_monitor(self):
        self._last_system_stats = None
        self.system_monitor = SystemMonitor(poll_interval=1.5)
        self.system_monitor.stats_updated.connect(self.system_stats_widget.update_stats)
        self.system_monitor.stats_updated.connect(self.perf_stats_widget.update_stats)
        self.system_monitor.stats_updated.connect(self._on_system_stats_updated)
        self.system_monitor.start()

        self._ui_timer = QTimer(self)
        self._ui_timer.setInterval(1000)
        self._ui_timer.timeout.connect(self._update_sidebar_status_card)
        self._ui_timer.start()

    # ------------------------------------------------------------------
    # File / Job management
    # ------------------------------------------------------------------
    def add_files_dialog(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Add .blend Files", "", "Blender Files (*.blend)")
        if paths:
            self.add_files(paths)

    def add_folder_dialog(self):
        folder = QFileDialog.getExistingDirectory(self, "Add Folder of .blend Files")
        if not folder:
            return
        found = []
        for root, _dirs, files in os.walk(folder):
            for f in files:
                if f.lower().endswith(".blend"):
                    found.append(os.path.join(root, f))
        if found:
            self.add_files(found)
        else:
            QMessageBox.information(self, "No Files Found", "No .blend files were found in that folder.")

    def add_files(self, paths: list):
        default_install = next((i for i in self.blender_installations if i.is_default), None)
        default_mode = settings.get("default_render_mode", "GLOBAL")
        for path in paths:
            job = RenderJob(blend_path=path)
            job.settings = self.global_settings_panel.get_settings().clone()
            job.settings.render_mode = default_mode
            if default_install:
                job.blender_exe = default_install.path
                job.blender_version = default_install.version
            self.queue_manager.add_job(job)
        self._update_action_states()
        log.info(f"Added {len(paths)} job(s) to the queue")

    def duplicate_selected(self):
        job_id = self.queue_table.selected_job_id()
        if job_id:
            self.queue_manager.duplicate_job(job_id)

    def delete_selected(self):
        job_id = self.queue_table.selected_job_id()
        if job_id:
            self.queue_manager.remove_job(job_id)

    def move_selected_up(self):
        job_id = self.queue_table.selected_job_id()
        if not job_id:
            return
        idx = next((i for i, j in enumerate(self.queue_manager.jobs) if j.job_id == job_id), None)
        if idx is not None and idx > 0:
            self.queue_manager.move_job(job_id, idx - 1)

    def move_selected_down(self):
        job_id = self.queue_table.selected_job_id()
        if not job_id:
            return
        idx = next((i for i, j in enumerate(self.queue_manager.jobs) if j.job_id == job_id), None)
        if idx is not None:
            self.queue_manager.move_job(job_id, idx + 1)

    def clear_completed(self):
        self.queue_manager.clear_completed()

    def edit_selected_settings(self):
        job_id = self.queue_table.selected_job_id()
        if not job_id:
            QMessageBox.information(self, "No Selection", "Select a job first.")
            return
        self.edit_job_settings(job_id)

    def edit_job_settings(self, job_id: str):
        job = self.queue_manager.get_job(job_id)
        if not job:
            return
        dialog = RenderSettingsDialog(job.settings, job.file_name, self)
        if dialog.exec():
            job.settings = dialog.get_settings()
            self.queue_manager.jobs_changed.emit()
            self._invalidate_diagnostics()

    def save_queue_dialog(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save Queue", "", "TRZX Queue (*.json)")
        if path:
            self.queue_manager.save_to_file(path)

    def load_queue_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, "Load Queue", "", "TRZX Queue (*.json)")
        if path:
            self.queue_manager.load_from_file(path)

    # ------------------------------------------------------------------
    # Native .trzx project files (File menu: New / Open / Save / Save As)
    # ------------------------------------------------------------------
    def new_project(self):
        if self.queue_manager.is_running:
            QMessageBox.warning(self, "Rendering in Progress",
                                 "Stop rendering before starting a new project.")
            return
        if not self._confirm_discard_changes():
            return

        self.queue_manager.new_queue()
        self.global_settings_panel.load_settings(RenderSettings())
        self._update_header_badges()
        self._diagnostics_summary = None
        self._diagnostics_valid = False
        self.queue_table.clear_diagnostics()

        self._current_project_path = None
        self._project_dirty = False
        self._update_window_title()
        self._update_action_states()
        self.status_message_label.setText("New project created.")

    def open_project_dialog(self):
        if not self._confirm_discard_changes():
            return
        start_dir = settings.get("last_project_dir", "") or ""
        path, _ = QFileDialog.getOpenFileName(self, "Open Project", start_dir, PROJECT_FILE_FILTER)
        if path:
            self.open_project(path)

    def open_project(self, path: str):
        """Loads a .trzx project, rebuilding the queue exactly as it was.
        Used by the Open Project... dialog, Recent Projects, drag & drop,
        and double-click launch (see main.py)."""
        if self.queue_manager.is_running:
            QMessageBox.warning(self, "Rendering in Progress",
                                 "Stop rendering before opening a different project.")
            return

        try:
            project = project_manager.load_project_file(path)
        except project_manager.ProjectLoadError as exc:
            QMessageBox.critical(self, "Couldn't Open Project", str(exc))
            return

        self.queue_manager.load_jobs_snapshot(project.jobs)
        self.global_settings_panel.load_settings(project.global_render_settings)
        settings.set("default_render_mode", project.default_render_mode)
        settings.set("auto_zip_output", project.auto_zip_output)
        self._update_header_badges()

        # Diagnostics results are optional/informational on reload - the
        # environment (Blender installs, disk state, hardware) may have
        # changed since the project was saved, so Start Render always
        # stays locked until Check Queue is explicitly re-run.
        self._diagnostics_summary = project.diagnostics_summary
        self._diagnostics_valid = False
        self.queue_table.clear_diagnostics()
        if project.diagnostics_summary:
            self._render_diagnostic_badges(project.diagnostics_summary)
            self.status_message_label.setText(
                "Project loaded. Please re-run Queue Diagnostics before rendering.")
        else:
            self.status_message_label.setText(f"Project loaded: {os.path.basename(path)}")

        self._current_project_path = path
        self._project_dirty = False
        settings.set("last_project_dir", os.path.dirname(path))
        project_manager.add_recent_project(path)
        self._update_recent_projects_menu()
        self._update_window_title()
        self._update_action_states()

    def save_project(self):
        if self._current_project_path:
            self._write_project(self._current_project_path)
        else:
            self.save_project_as()

    def save_project_as(self):
        start_dir = self._current_project_path or settings.get("last_project_dir", "") or ""
        path, _ = QFileDialog.getSaveFileName(self, "Save Project As", start_dir, PROJECT_FILE_FILTER)
        if path:
            self._write_project(project_manager.normalize_project_path(path))

    def _write_project(self, path: str):
        try:
            data = project_manager.build_project_dict(
                jobs=self.queue_manager.get_jobs_snapshot(),
                global_render_settings=self.global_settings_panel.get_settings(),
                queue_notes="",
                diagnostics_summary=self._diagnostics_summary,
            )
            project_manager.save_project_file(path, data)
        except Exception as exc:
            QMessageBox.critical(self, "Couldn't Save Project", f"Failed to save project:\n{exc}")
            return

        self._current_project_path = path
        self._project_dirty = False
        settings.set("last_project_dir", os.path.dirname(path))
        project_manager.add_recent_project(path)
        self._update_recent_projects_menu()
        self._update_window_title()
        self.status_message_label.setText(f"Project saved: {os.path.basename(path)}")

    def _confirm_discard_changes(self) -> bool:
        """Prompts 'Save Changes? / Don't Save / Cancel' if the current
        project has unsaved changes. Returns False if the caller should
        abort (Cancel, or Save was chosen but didn't complete)."""
        if not self._project_dirty:
            return True
        reply = QMessageBox.question(
            self, "Save Changes?",
            "This project has unsaved changes. Save before continuing?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save,
        )
        if reply == QMessageBox.StandardButton.Cancel:
            return False
        if reply == QMessageBox.StandardButton.Save:
            self.save_project()
            return not self._project_dirty  # False if Save As was cancelled
        return True  # Don't Save

    def _mark_project_dirty(self, *_args):
        if not self._project_dirty:
            self._project_dirty = True
            self._update_window_title()

    def _update_window_title(self):
        name = os.path.basename(self._current_project_path) if self._current_project_path \
            else "Untitled Project"
        marker = "*" if self._project_dirty else ""
        self.setWindowTitle(f"{marker}{name} - {WINDOW_TITLE}")

    def _update_recent_projects_menu(self):
        menu = self.recent_projects_menu
        menu.clear()
        recents = project_manager.load_recent_projects()
        if not recents:
            empty_action = menu.addAction("(No Recent Projects)")
            empty_action.setEnabled(False)
            return
        for path in recents:
            action = menu.addAction(os.path.basename(path))
            action.setToolTip(path)
            action.triggered.connect(lambda checked=False, p=path: self._open_recent_project(p))
        menu.addSeparator()
        clear_action = menu.addAction("Clear Recent Projects")
        clear_action.triggered.connect(self._clear_recent_projects)

    def _open_recent_project(self, path: str):
        if not self._confirm_discard_changes():
            return
        if not os.path.isfile(path):
            QMessageBox.warning(self, "File Not Found",
                                 f"This project file no longer exists:\n{path}")
            self._update_recent_projects_menu()
            return
        self.open_project(path)

    def _clear_recent_projects(self):
        project_manager.clear_recent_projects()
        self._update_recent_projects_menu()

    # ------------------------------------------------------------------
    # Drag & drop of a .trzx project onto the main window
    # ------------------------------------------------------------------
    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() and any(
            u.toLocalFile().lower().endswith(PROJECT_FILE_EXTENSION) for u in event.mimeData().urls()
        ):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event):
        urls = event.mimeData().urls() if event.mimeData().hasUrls() else []
        trzx_path = next(
            (u.toLocalFile() for u in urls if u.toLocalFile().lower().endswith(PROJECT_FILE_EXTENSION)),
            None,
        )
        if trzx_path:
            event.acceptProposedAction()
            if self._confirm_discard_changes():
                self.open_project(trzx_path)
        else:
            super().dropEvent(event)

    # ------------------------------------------------------------------
    # Playback controls
    # ------------------------------------------------------------------
    def start_queue(self):
        if not any(j.status == JobStatus.QUEUED for j in self.queue_manager.jobs):
            QMessageBox.information(self, "Nothing to Render", "There are no queued jobs.")
            return
        if not self._diagnostics_valid:
            QMessageBox.warning(
                self, "Queue Diagnostics Required",
                "Run Queue Diagnostics (Check Queue) before starting the render.",
            )
            return
        self._queue_start_time = time.time()
        self.queue_manager.start_queue()
        self._update_action_states()

    # ------------------------------------------------------------------
    # Queue Diagnostics (pre-flight check)
    # ------------------------------------------------------------------
    def check_queue(self):
        jobs = [j for j in self.queue_manager.jobs if j.status == JobStatus.QUEUED]
        if not jobs:
            QMessageBox.information(self, "Nothing to Check", "There are no queued jobs to check.")
            return

        engine = QueueDiagnosticsEngine(self.blender_installations, self)
        dialog = QueueDiagnosticsDialog(engine, jobs, self)
        dialog.exec()

        summary = dialog.summary
        self._diagnostics_summary = summary
        self._diagnostics_valid = bool(summary and summary.ready_to_render)
        if summary:
            self._mark_project_dirty()

        if summary:
            self._render_diagnostic_badges(summary)

            if summary.cancelled:
                self.status_message_label.setText("Queue Diagnostics cancelled - Start Render remains locked.")
            elif not self._diagnostics_valid:
                self.status_message_label.setText("Resolve all critical issues before rendering.")
            elif summary.total_warnings:
                self.status_message_label.setText("Warnings detected. Rendering can continue.")
            else:
                self.status_message_label.setText("Queue Diagnostics passed - ready to render.")

        self._update_action_states()

    def _render_diagnostic_badges(self, summary):
        """Paints per-job diagnostic badges/tooltips onto the queue table
        from a QueueDiagnosticsSummary - used both right after Check Queue
        runs and when restoring a summary that was saved in a .trzx project."""
        _DIAG_KEY = {DiagStatus.PASS: "pass", DiagStatus.WARN: "warn", DiagStatus.FAIL: "fail"}
        _DIAG_TEXT = {DiagStatus.PASS: "\U0001F7E2 Ready", DiagStatus.WARN: "\U0001F7E1 Warning",
                      DiagStatus.FAIL: "\U0001F534 Failed"}
        for report in summary.reports:
            key = _DIAG_KEY[report.overall_status]
            tooltip = "\n".join(f"{i.status.icon} {i.name}: {i.description}" for i in report.items)
            self.queue_table.set_job_diagnostic(report.job_id, key, _DIAG_TEXT[report.overall_status], tooltip)

    def _invalidate_diagnostics(self):
        """Called whenever the queue contents, job settings, global
        settings, Blender version, or Blend File Settings mode change.
        Locks Start Render again until Check Queue is re-run."""
        if not self._diagnostics_valid and self._diagnostics_summary is None:
            return  # nothing to invalidate yet - avoid noisy status messages on first load
        self._diagnostics_valid = False
        self._diagnostics_summary = None
        if hasattr(self, "queue_table"):
            self.queue_table.clear_diagnostics()
        if hasattr(self, "status_message_label"):
            self.status_message_label.setText("Queue modified. Please run Queue Diagnostics again.")
        self._update_action_states()

    def pause_queue(self):
        self.queue_manager.pause_queue()
        self._update_action_states()

    def resume_queue(self):
        self.queue_manager.resume_queue()
        self._update_action_states()

    def stop_queue(self):
        self.queue_manager.stop_queue()
        self._update_action_states()

    def skip_current(self):
        self.queue_manager.skip_current()

    def retry_failed(self):
        was_running = self.queue_manager.is_running
        self.queue_manager.retry_failed()
        if not was_running and not self._diagnostics_valid:
            # QueueManager.retry_failed() auto-starts the queue when it
            # wasn't already running; if Queue Diagnostics hasn't passed,
            # stop it immediately so retried jobs don't bypass the
            # Start Render lock, and ask the user to re-check first.
            self.queue_manager.stop_queue()
            QMessageBox.warning(
                self, "Queue Diagnostics Required",
                "Jobs were re-queued, but Start Render is locked. "
                "Run Queue Diagnostics (Check Queue) before rendering.",
            )
        self._update_action_states()

    def _update_action_states(self):
        running = self.queue_manager.is_running
        paused = self.queue_manager.is_paused
        self.play_btn.setEnabled(not running and self._diagnostics_valid)
        self.pause_btn.setEnabled(running and not paused)
        self.resume_btn.setEnabled(running and paused)
        self.stop_btn.setEnabled(running)
        self.skip_btn.setEnabled(running and not paused)

    # ------------------------------------------------------------------
    # Queue manager signal handlers
    # ------------------------------------------------------------------
    def _on_jobs_changed(self):
        self.queue_table.refresh(self.queue_manager.jobs)
        self._update_queue_count()
        self._invalidate_diagnostics()

    def _update_queue_count(self):
        n = len(self.queue_manager.jobs)
        self.queue_title_label.setText(f"RENDER QUEUE ({n})")
        self.jobs_count_label.setText(f"{n} Job{'s' if n != 1 else ''} in Queue")
        if hasattr(self, "queue_count_badge"):
            self.queue_count_badge.setText(str(n))

    def _on_job_status_changed(self, job_id: str):
        job = self.queue_manager.get_job(job_id)
        if job:
            self.queue_table.update_job_row(job)
        self._update_action_states()

    def _on_render_preview_status_changed(self, job_id: str):
        job = self.queue_manager.get_job(job_id)
        if not job:
            return
        if job.status == JobStatus.RENDERING:
            self.render_preview_panel.render_started()
        elif job.status in (JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.STOPPED, JobStatus.SKIPPED):
            still_rendering = any(j.status == JobStatus.RENDERING for j in self.queue_manager.jobs)
            if not still_rendering:
                self.render_preview_panel.render_finished(all_jobs_idle=True)

    def _on_job_progress(self, job_id: str, current: int, total: int):
        job = self.queue_manager.get_job(job_id)
        if job:
            self.queue_table.update_job_row(job)
            eta = job.eta_seconds
            self.remaining_chip.setText(_format_seconds(eta))
            self.sidebar_remaining_value.setText(_format_seconds(eta))
        self.status_message_label.setText(f"Rendering frame {current}/{total}")

    def _on_job_sample_progress(self, job_id: str, current: int, total: int):
        self.status_message_label.setText(f"Sample {current}/{total}")

    def _on_job_device_fallback(self, job_id: str, message: str):
        # The console already gets this line via job_log_line (and the
        # full reason is logged to disk by render_engine/gpu_detector);
        # the status bar gets a shorter heads-up so it's visible even if
        # the Logs tab isn't the active one, and a tray notification makes
        # sure an unexpected CPU fallback is never silent even if the user
        # isn't looking at the window at all.
        self.status_message_label.setText("GPU unavailable - rendering on CPU")
        job = self.queue_manager.get_job(job_id)
        job_label = job.file_name if job else job_id
        self.tray_icon.showMessage(
            APP_NAME,
            f"'{job_label}' fell back to CPU rendering: {message}",
            QSystemTrayIcon.MessageIcon.Warning,
        )

    def _on_overall_progress(self, completed: int, total: int):
        self.overall_progress_bar.setMaximum(max(1, total))
        self.overall_progress_bar.setValue(completed)
        self.overall_label.setText(f"{completed}/{total} completed")
        if self._queue_start_time:
            self.elapsed_chip.setText(_format_seconds(time.time() - self._queue_start_time))

    def _on_queue_finished(self):
        self._update_action_states()
        self.status_message_label.setText("Queue finished")
        self.remaining_chip.setText("--:--")
        self.sidebar_remaining_value.setText("--:--")

        if settings.get("play_sound_on_complete", True):
            play_notification_sound()
        if settings.get("show_desktop_notification", True):
            self.tray_icon.showMessage(APP_NAME, "Render queue finished.", QSystemTrayIcon.MessageIcon.Information)

        completed_jobs = [j for j in self.queue_manager.jobs if j.status == JobStatus.COMPLETED]
        if settings.get("open_output_on_complete", False) and completed_jobs:
            folder = completed_jobs[-1].settings.output_folder or os.path.dirname(completed_jobs[-1].blend_path)
            open_folder(folder)

        action = settings.get("post_render_action", "none")
        if action != "none":
            run_post_render_action(action)

    # ------------------------------------------------------------------
    # Mobile Companion broadcasts
    # ------------------------------------------------------------------
    def _on_system_stats_updated(self, stats):
        self._last_system_stats = stats

    def _push_companion_snapshot(self, *_args):
        try:
            snapshot = build_snapshot(
                self.queue_manager, self.blender_installations,
                getattr(self, "_last_system_stats", None),
            )
            self.companion_server.broadcast({"type": "snapshot", "data": snapshot})
        except Exception as exc:
            log.debug(f"Companion snapshot broadcast skipped: {exc}")

    def _companion_notify(self, event: str, message: str):
        self.companion_server.broadcast({"type": "notification", "event": event, "message": message})

    def _on_companion_job_status_changed(self, job_id: str):
        self._push_companion_snapshot()
        job = self.queue_manager.get_job(job_id)
        if not job:
            return
        if job.status == JobStatus.RENDERING:
            self._companion_notify("render_started", f"Rendering started: {job.file_name}")
        elif job.status == JobStatus.COMPLETED:
            self._companion_notify("render_completed", f"Render completed: {job.file_name}")
        elif job.status == JobStatus.FAILED:
            self._companion_notify("render_failed", f"Render failed: {job.file_name}")

    def _on_companion_queue_finished(self):
        self._push_companion_snapshot()
        self._companion_notify("queue_finished", "Queue finished")

    def _on_companion_frame_saved(self, job_id: str, filepath: str):
        preview_b64 = build_preview_thumbnail(filepath)
        if preview_b64:
            self.companion_server.broadcast({
                "type": "preview", "job_id": job_id, "image_b64": preview_b64,
            })

    # ------------------------------------------------------------------
    # Sidebar navigation
    # ------------------------------------------------------------------
    def _show_queue_view(self):
        pass  # Queue panel is always visible; reserved for future multi-view layouts.

    def open_blender_manager(self):
        dialog = BlenderManagerDialog(self.blender_installations, self)
        if dialog.exec():
            self.blender_installations = dialog.installations
            self._update_header_badges()
            self._invalidate_diagnostics()

    def open_app_settings(self):
        dialog = AppSettingsDialog(self)
        if dialog.exec():
            # AppSettingsDialog persists the chosen theme key straight to
            # settings; theme_manager's cached `current` isn't updated
            # until we call apply(), so read the fresh value from settings.
            self.apply_theme(settings.get("theme", theme_manager.current))

    def open_mobile_companion(self):
        dialog = MobileCompanionDialog(self.companion_pairing, self.companion_server, self)
        dialog.exec()

    def open_about_dialog(self):
        QMessageBox.about(
            self, f"About {APP_NAME}",
            f"<h3>{APP_NAME}</h3>"
            f"<p>{APP_SUBTITLE}</p>"
            f"<p>Version {APP_VERSION}</p>"
            f"<p>Theme: {theme_manager.current_label()}</p>"
            f"<p>Built by TheRizzX</p>"
        )

    # ------------------------------------------------------------------
    def apply_theme(self, theme: str):
        theme_manager.apply(self, theme)
        if hasattr(self, "_interior_background"):
            self._interior_background.set_theme_palette(theme_manager.get_palette())
        idx = self.theme_selector.findData(theme_manager.current)
        if idx >= 0 and self.theme_selector.currentIndex() != idx:
            self.theme_selector.blockSignals(True)
            self.theme_selector.setCurrentIndex(idx)
            self.theme_selector.blockSignals(False)

    def _on_theme_changed_externally(self, _theme: str):
        pass

    def closeEvent(self, event):
        if self.queue_manager.is_running:
            reply = QMessageBox.question(
                self, "Rendering in Progress",
                "A render job is currently running. Stop rendering and exit?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                event.ignore()
                return

        if not self._confirm_discard_changes():
            event.ignore()
            return

        # Makes sure the Blender QProcess (if any) is actually terminated
        # before we tear down the window it's parented under; otherwise it
        # can be left as an orphaned background process.
        self.queue_manager.shutdown()

        self.companion_server.stop()
        self.system_monitor.stop()
        self.system_monitor.wait(1000)
        if settings.get("autosave_queue", True):
            self.queue_manager._autosave()
        event.accept()
