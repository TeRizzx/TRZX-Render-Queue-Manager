"""
ui/dialogs/render_settings_dialog.py
---------------------------------------
Full per-job render settings editor: Engine/Device, Sampling, Denoising,
Resolution, Frame Range, Output, Output Format, Color, and Render Behavior.
Organized into tabs so the dialog stays manageable despite the very large
number of fields required by the spec.
"""

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QTabWidget, QWidget,
    QComboBox, QSpinBox, QDoubleSpinBox, QCheckBox, QLineEdit, QPushButton,
    QFileDialog, QDialogButtonBox, QGroupBox, QFrame, QLabel, QRadioButton,
    QButtonGroup
)

from core.app_config import (
    SUPPORTED_ENGINES, ENGINE_LABELS, DEVICE_TYPES, IMAGE_FORMATS,
    VIDEO_FORMATS, DENOISER_TYPES, RENDER_MODE_LABELS,
)
from render.render_settings import RenderSettings


class RenderSettingsDialog(QDialog):
    def __init__(self, settings: RenderSettings, job_name: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Job Settings - {job_name}" if job_name else "Job Settings")
        self.setMinimumSize(600, 680)
        self.settings = settings.clone()

        root = QVBoxLayout(self)

        mode_frame = QFrame()
        mode_frame.setObjectName("panel")
        mform = QVBoxLayout(mode_frame)
        mode_title = QLabel("RENDER MODE")
        mode_title.setStyleSheet("font-weight: 700; font-size: 11px; letter-spacing: 1px;")
        mform.addWidget(mode_title)

        self.mode_group = QButtonGroup(self)
        self.global_mode_radio = QRadioButton(RENDER_MODE_LABELS["GLOBAL"])
        self.global_mode_radio.setToolTip(
            "TRZX overrides this .blend file's render settings using the "
            "configuration below (current/default behavior)."
        )
        self.blend_mode_radio = QRadioButton(RENDER_MODE_LABELS["BLEND_FILE"])
        self.blend_mode_radio.setToolTip(
            "TRZX applies no overrides at all - Blender renders exactly as if "
            "you opened this file and pressed Render Animation / Render Image "
            "yourself, using every setting already saved inside it."
        )
        self.mode_group.addButton(self.global_mode_radio)
        self.mode_group.addButton(self.blend_mode_radio)
        mrow = QHBoxLayout()
        mrow.addWidget(self.global_mode_radio)
        mrow.addWidget(self.blend_mode_radio)
        mrow.addStretch()
        mform.addLayout(mrow)

        if self.settings.uses_blend_file_settings():
            self.blend_mode_radio.setChecked(True)
        else:
            self.global_mode_radio.setChecked(True)
        self.blend_mode_radio.toggled.connect(self._on_mode_toggled)

        root.addWidget(mode_frame)

        self.tabs = QTabWidget()
        root.addWidget(self.tabs)

        self._build_engine_tab()
        self._build_sampling_tab()
        self._build_resolution_tab()
        self._build_output_tab()
        self._build_behavior_tab()

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

        self._on_mode_toggled(self.blend_mode_radio.isChecked())

    def _on_mode_toggled(self, blend_file_checked: bool):
        # When "Use Blend File Render Settings" is selected, every other
        # field here is irrelevant - Blender will use its own saved
        # configuration - so disable the tabs to make that unambiguous.
        self.tabs.setEnabled(not blend_file_checked)

    # ------------------------------------------------------------------
    def _build_engine_tab(self):
        tab = QWidget()
        form = QFormLayout(tab)

        self.engine_combo = QComboBox()
        for eng in SUPPORTED_ENGINES:
            self.engine_combo.addItem(ENGINE_LABELS.get(eng, eng), eng)
        self.engine_combo.setCurrentIndex(max(0, SUPPORTED_ENGINES.index(self.settings.engine)
                                               if self.settings.engine in SUPPORTED_ENGINES else 0))
        form.addRow("Render Engine", self.engine_combo)

        self.device_combo = QComboBox()
        self.device_combo.addItems(DEVICE_TYPES)
        self.device_combo.setCurrentText(self.settings.device)
        form.addRow("Device", self.device_combo)

        self.tabs.addTab(tab, "Engine")

    def _build_sampling_tab(self):
        tab = QWidget()
        form = QFormLayout(tab)

        self.render_samples = QSpinBox()
        self.render_samples.setRange(1, 100000)
        self.render_samples.setValue(self.settings.render_samples)
        form.addRow("Render Samples", self.render_samples)

        self.viewport_samples = QSpinBox()
        self.viewport_samples.setRange(1, 10000)
        self.viewport_samples.setValue(self.settings.viewport_samples)
        form.addRow("Viewport Samples", self.viewport_samples)

        self.adaptive_sampling = QCheckBox("Enable Adaptive Sampling")
        self.adaptive_sampling.setChecked(self.settings.use_adaptive_sampling)
        form.addRow(self.adaptive_sampling)

        self.noise_threshold = QDoubleSpinBox()
        self.noise_threshold.setRange(0.0001, 1.0)
        self.noise_threshold.setDecimals(4)
        self.noise_threshold.setSingleStep(0.001)
        self.noise_threshold.setValue(self.settings.noise_threshold)
        form.addRow("Noise Threshold", self.noise_threshold)

        denoise_group = QGroupBox("Denoising")
        dform = QFormLayout(denoise_group)
        self.use_denoising = QCheckBox("Enable Denoising")
        self.use_denoising.setChecked(self.settings.use_denoising)
        dform.addRow(self.use_denoising)
        self.denoiser_combo = QComboBox()
        self.denoiser_combo.addItems(DENOISER_TYPES)
        self.denoiser_combo.setCurrentText(self.settings.denoiser)
        dform.addRow("Denoiser", self.denoiser_combo)
        form.addRow(denoise_group)

        self.tabs.addTab(tab, "Sampling")

    def _build_resolution_tab(self):
        tab = QWidget()
        form = QFormLayout(tab)

        self.res_x = QSpinBox()
        self.res_x.setRange(1, 20000)
        self.res_x.setValue(self.settings.resolution_x)
        form.addRow("Width (px)", self.res_x)

        self.res_y = QSpinBox()
        self.res_y.setRange(1, 20000)
        self.res_y.setValue(self.settings.resolution_y)
        form.addRow("Height (px)", self.res_y)

        self.res_pct = QSpinBox()
        self.res_pct.setRange(1, 400)
        self.res_pct.setSuffix(" %")
        self.res_pct.setValue(self.settings.resolution_percentage)
        form.addRow("Resolution Scale", self.res_pct)

        frame_group = QGroupBox("Frame Range")
        fform = QFormLayout(frame_group)
        self.render_animation = QCheckBox("Render Animation (uncheck for single frame)")
        self.render_animation.setChecked(self.settings.render_animation)
        fform.addRow(self.render_animation)
        self.frame_start = QSpinBox(); self.frame_start.setRange(0, 1000000)
        self.frame_start.setValue(self.settings.frame_start)
        fform.addRow("Start", self.frame_start)
        self.frame_end = QSpinBox(); self.frame_end.setRange(0, 1000000)
        self.frame_end.setValue(self.settings.frame_end)
        fform.addRow("End", self.frame_end)
        self.frame_step = QSpinBox(); self.frame_step.setRange(1, 1000)
        self.frame_step.setValue(self.settings.frame_step)
        fform.addRow("Step", self.frame_step)
        self.fps = QSpinBox(); self.fps.setRange(1, 500)
        self.fps.setValue(self.settings.fps)
        fform.addRow("Frame Rate (fps)", self.fps)
        form.addRow(frame_group)

        self.tabs.addTab(tab, "Resolution")

    def _build_output_tab(self):
        tab = QWidget()
        form = QFormLayout(tab)

        folder_row = QHBoxLayout()
        self.output_folder = QLineEdit(self.settings.output_folder)
        browse_btn = QPushButton("Browse...")
        browse_btn.clicked.connect(self._browse_output_folder)
        folder_row.addWidget(self.output_folder)
        folder_row.addWidget(browse_btn)
        form.addRow("Output Folder", folder_row)

        self.auto_create_folder = QCheckBox("Auto-create folder if missing")
        self.auto_create_folder.setChecked(self.settings.auto_create_folder)
        form.addRow(self.auto_create_folder)

        self.file_name_prefix = QLineEdit(self.settings.file_name_prefix)
        self.file_name_prefix.setPlaceholderText("e.g. shot010_")
        form.addRow("File Name Prefix", self.file_name_prefix)

        self.overwrite = QCheckBox("Overwrite existing files")
        self.overwrite.setChecked(self.settings.overwrite_existing)
        form.addRow(self.overwrite)

        self.placeholders = QCheckBox("Write placeholder files")
        self.placeholders.setChecked(self.settings.write_placeholder_files)
        form.addRow(self.placeholders)

        self.output_format = QComboBox()
        self.output_format.addItems(IMAGE_FORMATS + VIDEO_FORMATS)
        self.output_format.setCurrentText(self.settings.output_format)
        form.addRow("Output Format", self.output_format)

        self.color_mode = QComboBox()
        self.color_mode.addItems(["RGB", "RGBA"])
        self.color_mode.setCurrentText(self.settings.color_mode)
        form.addRow("Color Mode", self.color_mode)

        self.color_depth = QComboBox()
        self.color_depth.addItems(["8", "16", "32"])
        self.color_depth.setCurrentText(self.settings.color_depth)
        form.addRow("Color Depth", self.color_depth)

        self.compression = QSpinBox()
        self.compression.setRange(0, 100)
        self.compression.setValue(self.settings.compression)
        form.addRow("Compression", self.compression)

        self.view_transform = QComboBox()
        self.view_transform.addItems(["Standard", "AgX", "Filmic", "False Color", "Raw"])
        self.view_transform.setCurrentText(self.settings.color_management_view_transform)
        form.addRow("Color Management", self.view_transform)

        self.tabs.addTab(tab, "Output")

    def _build_behavior_tab(self):
        tab = QWidget()
        form = QFormLayout(tab)

        self.transparent_bg = QCheckBox("Transparent Background")
        self.transparent_bg.setChecked(self.settings.transparent_background)
        form.addRow(self.transparent_bg)

        self.motion_blur = QCheckBox("Motion Blur")
        self.motion_blur.setChecked(self.settings.use_motion_blur)
        form.addRow(self.motion_blur)

        self.persistent_data = QCheckBox("Persistent Data")
        self.persistent_data.setChecked(self.settings.use_persistent_data)
        form.addRow(self.persistent_data)

        self.simplify_enabled = QCheckBox("Enable Simplify")
        self.simplify_enabled.setChecked(self.settings.simplify_enabled)
        form.addRow(self.simplify_enabled)

        self.simplify_subdivision = QSpinBox()
        self.simplify_subdivision.setRange(0, 10)
        self.simplify_subdivision.setValue(self.settings.simplify_subdivision)
        form.addRow("Simplify Subdivision", self.simplify_subdivision)

        self.film_exposure = QDoubleSpinBox()
        self.film_exposure.setRange(0.0, 10.0)
        self.film_exposure.setSingleStep(0.1)
        self.film_exposure.setValue(self.settings.film_exposure)
        form.addRow("Film Exposure", self.film_exposure)

        self.tile_size = QSpinBox()
        self.tile_size.setRange(8, 8192)
        self.tile_size.setValue(self.settings.tile_size)
        form.addRow("Tile Size", self.tile_size)

        self.memory_cache = QCheckBox("Use Memory Cache")
        self.memory_cache.setChecked(self.settings.use_memory_cache)
        form.addRow(self.memory_cache)

        self.tabs.addTab(tab, "Render Behavior")

    def _browse_output_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Select Output Folder", self.output_folder.text())
        if folder:
            self.output_folder.setText(folder)

    # ------------------------------------------------------------------
    def get_settings(self) -> RenderSettings:
        s = self.settings
        s.render_mode = "BLEND_FILE" if self.blend_mode_radio.isChecked() else "GLOBAL"
        s.engine = self.engine_combo.currentData()
        s.device = self.device_combo.currentText()

        s.render_samples = self.render_samples.value()
        s.viewport_samples = self.viewport_samples.value()
        s.use_adaptive_sampling = self.adaptive_sampling.isChecked()
        s.noise_threshold = self.noise_threshold.value()
        s.use_denoising = self.use_denoising.isChecked()
        s.denoiser = self.denoiser_combo.currentText()

        s.resolution_x = self.res_x.value()
        s.resolution_y = self.res_y.value()
        s.resolution_percentage = self.res_pct.value()

        s.render_animation = self.render_animation.isChecked()
        s.frame_start = self.frame_start.value()
        s.frame_end = self.frame_end.value()
        s.frame_step = self.frame_step.value()
        s.fps = self.fps.value()

        s.output_folder = self.output_folder.text()
        s.auto_create_folder = self.auto_create_folder.isChecked()
        s.file_name_prefix = self.file_name_prefix.text()
        s.overwrite_existing = self.overwrite.isChecked()
        s.write_placeholder_files = self.placeholders.isChecked()
        s.output_format = self.output_format.currentText()
        s.color_mode = self.color_mode.currentText()
        s.color_depth = self.color_depth.currentText()
        s.compression = self.compression.value()
        s.color_management_view_transform = self.view_transform.currentText()

        s.transparent_background = self.transparent_bg.isChecked()
        s.use_motion_blur = self.motion_blur.isChecked()
        s.use_persistent_data = self.persistent_data.isChecked()
        s.simplify_enabled = self.simplify_enabled.isChecked()
        s.simplify_subdivision = self.simplify_subdivision.value()
        s.film_exposure = self.film_exposure.value()
        s.tile_size = self.tile_size.value()
        s.use_memory_cache = self.memory_cache.isChecked()

        return s
