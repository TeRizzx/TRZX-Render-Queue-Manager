"""
ui/widgets/global_settings_panel.py
--------------------------------------
The right-hand "GLOBAL RENDER SETTINGS" panel. Holds one RenderSettings
instance that the user edits directly (Basic / Output / Advanced tabs),
then can push out to every job in the queue with "Apply to All", or use
as the starting point for newly added jobs.

This does not replace per-job settings (ui/dialogs/render_settings_dialog.py
still exists for overriding a single job) - it's an additive, faster way
to configure everything at once, matching the reference UI's right panel.
"""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QTabWidget, QLabel,
    QComboBox, QSpinBox, QDoubleSpinBox, QCheckBox, QLineEdit, QPushButton,
    QFileDialog, QFrame, QSlider
)
from PySide6.QtCore import Qt

from core.app_config import (
    SUPPORTED_ENGINES, ENGINE_LABELS, DEVICE_TYPES, IMAGE_FORMATS,
    VIDEO_FORMATS, DENOISER_TYPES,
)
from render.render_settings import RenderSettings


class GlobalSettingsPanel(QFrame):
    settingsChanged = Signal()
    applyToAllRequested = Signal()

    def __init__(self, parent=None, show_header: bool = True):
        super().__init__(parent)
        self.setObjectName("panel")
        self.settings = RenderSettings()

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # When embedded under the shared segmented-switch header (see
        # ui/widgets/right_panel.py), the title + reset/export/import
        # buttons live in that shared header instead of a second one
        # here - but the buttons themselves are still created below so
        # the wrapper can place them.
        if show_header:
            root.addWidget(self._build_panel_header())
        else:
            self._build_header_buttons()

        self.tabs = QTabWidget()
        body_wrap = QWidget()
        body_layout = QVBoxLayout(body_wrap)
        body_layout.setContentsMargins(14, 10, 14, 10)
        body_layout.addWidget(self.tabs)
        root.addWidget(body_wrap, stretch=1)

        self._build_basic_tab()
        self._build_output_tab()
        self._build_advanced_tab()

        apply_row = QHBoxLayout()
        apply_row.setContentsMargins(14, 6, 14, 14)
        self.apply_all_btn = QPushButton("\u2b06  APPLY TO ALL")
        self.apply_all_btn.setObjectName("accentButton")
        self.apply_all_btn.clicked.connect(self.applyToAllRequested.emit)
        apply_row.addWidget(self.apply_all_btn)
        root.addLayout(apply_row)

        self._load_from_settings(self.settings)

    # ------------------------------------------------------------------
    def _build_header_buttons(self):
        """Create the reset/export/import icon buttons (idempotent)."""
        if getattr(self, "reset_btn", None) is not None:
            return

        self.reset_btn = QPushButton("\u21ba")
        self.reset_btn.setObjectName("iconButton")
        self.reset_btn.setToolTip("Reset to Default")
        self.reset_btn.setFixedSize(28, 28)
        self.reset_btn.clicked.connect(self.reset_to_default)

        self.export_btn = QPushButton("\u21e9")
        self.export_btn.setObjectName("iconButton")
        self.export_btn.setToolTip("Export Settings")
        self.export_btn.setFixedSize(28, 28)
        self.export_btn.clicked.connect(self.export_settings)

        self.import_btn = QPushButton("\u21e7")
        self.import_btn.setObjectName("iconButton")
        self.import_btn.setToolTip("Import Settings")
        self.import_btn.setFixedSize(28, 28)
        self.import_btn.clicked.connect(self.import_settings)

    def _build_panel_header(self) -> QFrame:
        header = QFrame()
        header.setObjectName("panelHeader")
        layout = QHBoxLayout(header)
        layout.setContentsMargins(14, 12, 14, 12)

        title = QLabel("GLOBAL RENDER SETTINGS")
        title.setObjectName("panelTitle")
        layout.addWidget(title)
        layout.addStretch()

        self._build_header_buttons()
        layout.addWidget(self.reset_btn)
        layout.addWidget(self.export_btn)
        layout.addWidget(self.import_btn)

        return header

    # ------------------------------------------------------------------
    def _build_basic_tab(self):
        tab = QWidget()
        form = QFormLayout(tab)
        form.setSpacing(10)

        self.engine_combo = QComboBox()
        for eng in SUPPORTED_ENGINES:
            self.engine_combo.addItem(ENGINE_LABELS.get(eng, eng), eng)
        self.engine_combo.currentIndexChanged.connect(self._emit_changed)
        form.addRow("Render Engine", self.engine_combo)

        self.device_combo = QComboBox()
        self.device_combo.addItems(DEVICE_TYPES)
        self.device_combo.currentTextChanged.connect(self._emit_changed)
        form.addRow("Device", self.device_combo)

        self.compute_backend_combo = QComboBox()
        self.compute_backend_combo.addItems(["CUDA", "OPTIX", "HIP", "ONEAPI", "METAL", "NONE"])
        self.compute_backend_combo.currentTextChanged.connect(self._emit_changed)
        form.addRow("Compute Backend", self.compute_backend_combo)

        self.render_samples = QSpinBox()
        self.render_samples.setRange(1, 100000)
        self.render_samples.valueChanged.connect(self._emit_changed)
        form.addRow("Samples", self.render_samples)

        self.adaptive_sampling = QCheckBox("Adaptive Sampling")
        self.adaptive_sampling.stateChanged.connect(self._emit_changed)
        form.addRow(self.adaptive_sampling)

        self.noise_threshold = QDoubleSpinBox()
        self.noise_threshold.setRange(0.0001, 1.0)
        self.noise_threshold.setDecimals(4)
        self.noise_threshold.setSingleStep(0.001)
        self.noise_threshold.valueChanged.connect(self._emit_changed)
        form.addRow("Noise Threshold", self.noise_threshold)

        self.denoiser_combo = QComboBox()
        self.denoiser_combo.addItems(DENOISER_TYPES)
        self.denoiser_combo.currentTextChanged.connect(self._emit_changed)
        form.addRow("Denoiser", self.denoiser_combo)

        res_row = QHBoxLayout()
        self.res_x = QSpinBox(); self.res_x.setRange(1, 20000)
        self.res_y = QSpinBox(); self.res_y.setRange(1, 20000)
        self.res_x.valueChanged.connect(self._emit_changed)
        self.res_y.valueChanged.connect(self._emit_changed)
        res_row.addWidget(self.res_x)
        res_row.addWidget(QLabel("x"))
        res_row.addWidget(self.res_y)
        form.addRow("Resolution", res_row)

        pct_row = QHBoxLayout()
        self.res_pct_slider = QSlider(Qt.Orientation.Horizontal)
        self.res_pct_slider.setRange(1, 400)
        self.res_pct_label = QLabel("100%")
        self.res_pct_label.setFixedWidth(40)
        self.res_pct_slider.valueChanged.connect(self._on_res_pct_changed)
        pct_row.addWidget(self.res_pct_slider)
        pct_row.addWidget(self.res_pct_label)
        form.addRow("Resolution %", pct_row)

        frame_row = QHBoxLayout()
        self.frame_start = QSpinBox(); self.frame_start.setRange(0, 1000000)
        self.frame_end = QSpinBox(); self.frame_end.setRange(0, 1000000)
        self.frame_start.valueChanged.connect(self._emit_changed)
        self.frame_end.valueChanged.connect(self._emit_changed)
        frame_row.addWidget(self.frame_start)
        frame_row.addWidget(QLabel("-"))
        frame_row.addWidget(self.frame_end)
        form.addRow("Frame Range", frame_row)

        self.frame_step = QSpinBox(); self.frame_step.setRange(1, 1000)
        self.frame_step.valueChanged.connect(self._emit_changed)
        form.addRow("Frame Step", self.frame_step)

        self.fps = QSpinBox(); self.fps.setRange(1, 500)
        self.fps.valueChanged.connect(self._emit_changed)
        form.addRow("FPS", self.fps)

        self.render_animation = QCheckBox("Render Animation (uncheck = single frame)")
        self.render_animation.stateChanged.connect(self._emit_changed)
        form.addRow(self.render_animation)

        self.tabs.addTab(tab, "BASIC")

    def _on_res_pct_changed(self, value: int):
        self.res_pct_label.setText(f"{value}%")
        self._emit_changed()

    # ------------------------------------------------------------------
    def _build_output_tab(self):
        tab = QWidget()
        form = QFormLayout(tab)
        form.setSpacing(10)

        self.output_format = QComboBox()
        self.output_format.addItems(IMAGE_FORMATS + VIDEO_FORMATS)
        self.output_format.currentTextChanged.connect(self._emit_changed)
        form.addRow("Output Format", self.output_format)

        self.color_mode = QComboBox()
        self.color_mode.addItems(["RGB", "RGBA"])
        self.color_mode.currentTextChanged.connect(self._emit_changed)
        form.addRow("Color Mode", self.color_mode)

        self.color_depth = QComboBox()
        self.color_depth.addItems(["8", "16", "32"])
        self.color_depth.currentTextChanged.connect(self._emit_changed)
        form.addRow("Color Depth", self.color_depth)

        comp_row = QHBoxLayout()
        self.compression_slider = QSlider(Qt.Orientation.Horizontal)
        self.compression_slider.setRange(0, 100)
        self.compression_label = QLabel("15%")
        self.compression_label.setFixedWidth(40)
        self.compression_slider.valueChanged.connect(self._on_compression_changed)
        comp_row.addWidget(self.compression_slider)
        comp_row.addWidget(self.compression_label)
        form.addRow("Compression", comp_row)

        self.view_transform = QComboBox()
        self.view_transform.addItems(["Standard", "AgX", "Filmic", "False Color", "Raw"])
        self.view_transform.currentTextChanged.connect(self._emit_changed)
        form.addRow("Color Management", self.view_transform)

        folder_row = QHBoxLayout()
        self.output_folder = QLineEdit()
        self.output_folder.textChanged.connect(self._emit_changed)
        browse_btn = QPushButton("\U0001F4C1")
        browse_btn.setObjectName("iconButton")
        browse_btn.setFixedSize(28, 28)
        browse_btn.clicked.connect(self._browse_output_folder)
        folder_row.addWidget(self.output_folder)
        folder_row.addWidget(browse_btn)
        form.addRow("Output Path", folder_row)

        self.auto_create_folder = QCheckBox("Auto-create folder if missing")
        self.auto_create_folder.stateChanged.connect(self._emit_changed)
        form.addRow(self.auto_create_folder)

        self.file_name_prefix = QLineEdit()
        self.file_name_prefix.setPlaceholderText("e.g. shot010_")
        self.file_name_prefix.textChanged.connect(self._emit_changed)
        form.addRow("File Name Prefix", self.file_name_prefix)

        self.overwrite = QCheckBox("Overwrite existing files")
        self.overwrite.stateChanged.connect(self._emit_changed)
        form.addRow(self.overwrite)

        self.tabs.addTab(tab, "OUTPUT")

    def _on_compression_changed(self, value: int):
        self.compression_label.setText(f"{value}%")
        self._emit_changed()

    # ------------------------------------------------------------------
    def _build_advanced_tab(self):
        tab = QWidget()
        form = QFormLayout(tab)
        form.setSpacing(10)

        self.transparent_bg = QCheckBox("Transparent Background")
        self.transparent_bg.stateChanged.connect(self._emit_changed)
        form.addRow(self.transparent_bg)

        self.motion_blur = QCheckBox("Motion Blur")
        self.motion_blur.stateChanged.connect(self._emit_changed)
        form.addRow(self.motion_blur)

        self.persistent_data = QCheckBox("Persistent Data")
        self.persistent_data.stateChanged.connect(self._emit_changed)
        form.addRow(self.persistent_data)

        self.simplify_enabled = QCheckBox("Enable Simplify")
        self.simplify_enabled.stateChanged.connect(self._emit_changed)
        form.addRow(self.simplify_enabled)

        self.simplify_subdivision = QSpinBox()
        self.simplify_subdivision.setRange(0, 10)
        self.simplify_subdivision.valueChanged.connect(self._emit_changed)
        form.addRow("Simplify Subdivision", self.simplify_subdivision)

        self.film_exposure = QDoubleSpinBox()
        self.film_exposure.setRange(0.0, 10.0)
        self.film_exposure.setSingleStep(0.1)
        self.film_exposure.valueChanged.connect(self._emit_changed)
        form.addRow("Film Exposure", self.film_exposure)

        self.tile_size = QSpinBox()
        self.tile_size.setRange(8, 8192)
        self.tile_size.valueChanged.connect(self._emit_changed)
        form.addRow("Tile Size", self.tile_size)

        self.memory_cache = QCheckBox("Use Memory Cache")
        self.memory_cache.stateChanged.connect(self._emit_changed)
        form.addRow(self.memory_cache)

        self.use_denoising = QCheckBox("Enable Denoising")
        self.use_denoising.stateChanged.connect(self._emit_changed)
        form.addRow(self.use_denoising)

        self.write_placeholders = QCheckBox("Write Placeholder Files")
        self.write_placeholders.stateChanged.connect(self._emit_changed)
        form.addRow(self.write_placeholders)

        self.tabs.addTab(tab, "ADVANCED")

    def _browse_output_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Select Output Folder", self.output_folder.text())
        if folder:
            self.output_folder.setText(folder)

    # ------------------------------------------------------------------
    # Load / read settings
    # ------------------------------------------------------------------
    def _load_from_settings(self, s: RenderSettings):
        self._blocking = True
        idx = SUPPORTED_ENGINES.index(s.engine) if s.engine in SUPPORTED_ENGINES else 0
        self.engine_combo.setCurrentIndex(idx)
        self.device_combo.setCurrentText(s.device if s.device in DEVICE_TYPES else "GPU")
        self.render_samples.setValue(s.render_samples)
        self.adaptive_sampling.setChecked(s.use_adaptive_sampling)
        self.noise_threshold.setValue(s.noise_threshold)
        self.denoiser_combo.setCurrentText(s.denoiser)
        self.res_x.setValue(s.resolution_x)
        self.res_y.setValue(s.resolution_y)
        self.res_pct_slider.setValue(s.resolution_percentage)
        self.frame_start.setValue(s.frame_start)
        self.frame_end.setValue(s.frame_end)
        self.frame_step.setValue(s.frame_step)
        self.fps.setValue(s.fps)
        self.render_animation.setChecked(s.render_animation)

        self.output_format.setCurrentText(s.output_format)
        self.color_mode.setCurrentText(s.color_mode)
        self.color_depth.setCurrentText(s.color_depth)
        self.compression_slider.setValue(s.compression)
        self.view_transform.setCurrentText(s.color_management_view_transform)
        self.output_folder.setText(s.output_folder)
        self.auto_create_folder.setChecked(s.auto_create_folder)
        self.file_name_prefix.setText(s.file_name_prefix)
        self.overwrite.setChecked(s.overwrite_existing)

        self.transparent_bg.setChecked(s.transparent_background)
        self.motion_blur.setChecked(s.use_motion_blur)
        self.persistent_data.setChecked(s.use_persistent_data)
        self.simplify_enabled.setChecked(s.simplify_enabled)
        self.simplify_subdivision.setValue(s.simplify_subdivision)
        self.film_exposure.setValue(s.film_exposure)
        self.tile_size.setValue(s.tile_size)
        self.memory_cache.setChecked(s.use_memory_cache)
        self.use_denoising.setChecked(s.use_denoising)
        self.write_placeholders.setChecked(s.write_placeholder_files)
        self._blocking = False

    def load_settings(self, s: RenderSettings):
        """Public entry point for restoring the panel from a RenderSettings
        instance (e.g. when opening a .trzx project). Does not emit
        settingsChanged, matching the initial-load behavior in __init__."""
        self.settings = s
        self._load_from_settings(s)

    def get_settings(self) -> RenderSettings:
        s = self.settings
        s.engine = self.engine_combo.currentData()
        s.device = self.device_combo.currentText()
        s.render_samples = self.render_samples.value()
        s.use_adaptive_sampling = self.adaptive_sampling.isChecked()
        s.noise_threshold = self.noise_threshold.value()
        s.denoiser = self.denoiser_combo.currentText()
        s.use_denoising = self.use_denoising.isChecked()

        s.resolution_x = self.res_x.value()
        s.resolution_y = self.res_y.value()
        s.resolution_percentage = self.res_pct_slider.value()

        s.render_animation = self.render_animation.isChecked()
        s.frame_start = self.frame_start.value()
        s.frame_end = self.frame_end.value()
        s.frame_step = self.frame_step.value()
        s.fps = self.fps.value()

        s.output_format = self.output_format.currentText()
        s.color_mode = self.color_mode.currentText()
        s.color_depth = self.color_depth.currentText()
        s.compression = self.compression_slider.value()
        s.color_management_view_transform = self.view_transform.currentText()
        s.output_folder = self.output_folder.text()
        s.auto_create_folder = self.auto_create_folder.isChecked()
        s.file_name_prefix = self.file_name_prefix.text()
        s.overwrite_existing = self.overwrite.isChecked()
        s.write_placeholder_files = self.write_placeholders.isChecked()

        s.transparent_background = self.transparent_bg.isChecked()
        s.use_motion_blur = self.motion_blur.isChecked()
        s.use_persistent_data = self.persistent_data.isChecked()
        s.simplify_enabled = self.simplify_enabled.isChecked()
        s.simplify_subdivision = self.simplify_subdivision.value()
        s.film_exposure = self.film_exposure.value()
        s.tile_size = self.tile_size.value()
        s.use_memory_cache = self.memory_cache.isChecked()

        return s

    def compute_backend(self) -> str:
        return self.compute_backend_combo.currentText()

    def _emit_changed(self, *_args):
        if getattr(self, "_blocking", False):
            return
        self.settingsChanged.emit()

    # ------------------------------------------------------------------
    # Toolbar actions
    # ------------------------------------------------------------------
    def reset_to_default(self):
        self._load_from_settings(RenderSettings())
        self._emit_changed()

    def export_settings(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export Global Render Settings", "", "TRZX Settings (*.json)")
        if not path:
            return
        import json
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.get_settings().to_dict(), f, indent=2)

    def import_settings(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import Global Render Settings", "", "TRZX Settings (*.json)")
        if not path:
            return
        import json
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        self._load_from_settings(RenderSettings.from_dict(data))
        self._emit_changed()
