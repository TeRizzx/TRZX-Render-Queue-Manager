"""
ui/widgets/right_panel.py
----------------------------
Wraps the right-hand dock in a segmented switch + stacked view:

    [ Global Settings | Render Preview ]
    --------------------------------------
    <GlobalSettingsPanel>  or  <RenderPreviewPanel>

The switch replaces the old static "GLOBAL RENDER SETTINGS" title.
Switching segments crossfades the body (QGraphicsOpacityEffect fade-out
-> swap page -> fade-in) instead of hard-cutting, per the "smoothly
transition between these two views" requirement.

The reset/export/import icon buttons only make sense for Global
Settings, so they live in this shared header and are hidden while
Render Preview is active, rather than being duplicated per-view.
"""

from PySide6.QtCore import Qt, QPropertyAnimation, QEasingCurve
from PySide6.QtWidgets import (
    QFrame, QVBoxLayout, QHBoxLayout, QStackedWidget, QPushButton,
    QButtonGroup, QGraphicsOpacityEffect, QSizePolicy,
)

from ui.widgets.global_settings_panel import GlobalSettingsPanel
from ui.widgets.render_preview_panel import RenderPreviewPanel

VIEW_GLOBAL_SETTINGS = 0
VIEW_RENDER_PREVIEW = 1


class RightPanel(QFrame):
    FADE_MS = 180

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("panel")

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # Build the panels first so the header (built next) can host
        # their reset/export/import buttons.
        self.global_settings_panel = GlobalSettingsPanel(show_header=False)
        self.render_preview_panel = RenderPreviewPanel()

        root.addWidget(self._build_header())

        # -- stacked body ------------------------------------------------
        self.stack = QStackedWidget()
        self.stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.stack.addWidget(self.global_settings_panel)   # index 0
        self.stack.addWidget(self.render_preview_panel)     # index 1

        self._stack_opacity = QGraphicsOpacityEffect(self.stack)
        self._stack_opacity.setOpacity(1.0)
        self.stack.setGraphicsEffect(self._stack_opacity)
        self._fade_anim = None
        self._pending_index = None

        body_wrap = _StackHost(self.stack)
        root.addWidget(body_wrap, stretch=1)

        self._sync_header_buttons_visibility(VIEW_GLOBAL_SETTINGS)

    # ------------------------------------------------------------------
    def _build_header(self) -> QFrame:
        header = QFrame()
        header.setObjectName("panelHeader")
        layout = QHBoxLayout(header)
        layout.setContentsMargins(10, 10, 10, 10)

        # Segmented switch - replaces the old static panel title.
        switch = QFrame()
        switch.setObjectName("segmentedSwitch")
        switch_layout = QHBoxLayout(switch)
        switch_layout.setContentsMargins(3, 3, 3, 3)
        switch_layout.setSpacing(2)

        self.global_settings_tab = QPushButton("Global Settings")
        self.render_preview_tab = QPushButton("Render Preview")
        for btn in (self.global_settings_tab, self.render_preview_tab):
            btn.setObjectName("segmentTab")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            switch_layout.addWidget(btn)

        self.global_settings_tab.setChecked(True)

        self.view_switch_group = QButtonGroup(self)
        self.view_switch_group.setExclusive(True)
        self.view_switch_group.addButton(self.global_settings_tab, VIEW_GLOBAL_SETTINGS)
        self.view_switch_group.addButton(self.render_preview_tab, VIEW_RENDER_PREVIEW)
        self.view_switch_group.idClicked.connect(self._on_view_switched)

        layout.addWidget(switch)
        layout.addStretch()

        # Global-Settings-only actions (reset/export/import). The
        # QPushButton objects were created inside global_settings_panel
        # (built with show_header=False, so it never parented them into
        # its own header) - reparenting them here just means adding them
        # to this layout.
        layout.addWidget(self.global_settings_panel.reset_btn)
        layout.addWidget(self.global_settings_panel.export_btn)
        layout.addWidget(self.global_settings_panel.import_btn)

        return header

    # ------------------------------------------------------------------
    def _on_view_switched(self, view_id: int):
        self._crossfade_to(view_id)
        self._sync_header_buttons_visibility(view_id)

    def _sync_header_buttons_visibility(self, view_id: int):
        is_settings = view_id == VIEW_GLOBAL_SETTINGS
        for btn in (
            self.global_settings_panel.reset_btn,
            self.global_settings_panel.export_btn,
            self.global_settings_panel.import_btn,
        ):
            btn.setVisible(is_settings)

    def _crossfade_to(self, index: int):
        if self.stack.currentIndex() == index:
            return
        self._pending_index = index
        if self._fade_anim is not None:
            self._fade_anim.stop()

        fade_out = QPropertyAnimation(self._stack_opacity, b"opacity", self)
        fade_out.setDuration(self.FADE_MS)
        fade_out.setStartValue(self._stack_opacity.opacity())
        fade_out.setEndValue(0.0)
        fade_out.setEasingCurve(QEasingCurve.Type.InOutQuad)
        fade_out.finished.connect(self._swap_and_fade_in)
        self._fade_anim = fade_out
        fade_out.start()

    def _swap_and_fade_in(self):
        if self._pending_index is not None:
            self.stack.setCurrentIndex(self._pending_index)
            self._pending_index = None

        fade_in = QPropertyAnimation(self._stack_opacity, b"opacity", self)
        fade_in.setDuration(self.FADE_MS)
        fade_in.setStartValue(0.0)
        fade_in.setEndValue(1.0)
        fade_in.setEasingCurve(QEasingCurve.Type.InOutQuad)
        self._fade_anim = fade_in
        fade_in.start()


class _StackHost(QFrame):
    """Thin transparent host so the QStackedWidget's opacity effect has
    a stable, non-panel-styled container to live in (applying a graphics
    effect directly to widgets already inside a styled QFrame layout can
    fight Qt's style caching on some platforms)."""

    def __init__(self, stack: QStackedWidget, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(stack)
