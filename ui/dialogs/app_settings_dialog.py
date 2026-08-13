"""
ui/dialogs/app_settings_dialog.py
------------------------------------
Global application preferences: theme, post-render action, notifications,
autosave/crash-recovery toggles. Persisted via core.settings_manager.
"""

from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QFormLayout, QComboBox, QCheckBox,
    QDialogButtonBox, QLabel
)

from core.app_config import APP_NAME, APP_VERSION, RENDER_MODES, RENDER_MODE_LABELS
from core.settings_manager import settings
from ui.theme_manager import theme_manager


class AppSettingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Settings - {APP_NAME}")
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.theme_combo = QComboBox()
        for key, label in theme_manager.available_themes():
            self.theme_combo.addItem(label, key)
        current_idx = self.theme_combo.findData(theme_manager.current)
        self.theme_combo.setCurrentIndex(max(0, current_idx))
        form.addRow("Theme", self.theme_combo)

        self.default_render_mode_combo = QComboBox()
        for mode in RENDER_MODES:
            self.default_render_mode_combo.addItem(RENDER_MODE_LABELS[mode], mode)
        current_mode_idx = self.default_render_mode_combo.findData(
            settings.get("default_render_mode", "GLOBAL")
        )
        self.default_render_mode_combo.setCurrentIndex(max(0, current_mode_idx))
        self.default_render_mode_combo.setToolTip(
            "The render mode newly added jobs start with. Each job can still "
            "be switched individually in its own Job Settings."
        )
        form.addRow("Default Render Mode", self.default_render_mode_combo)

        self.post_render_combo = QComboBox()
        self.post_render_combo.addItems(["none", "shutdown", "sleep", "hibernate"])
        self.post_render_combo.setCurrentText(settings.get("post_render_action", "none"))
        form.addRow("After Queue Finishes", self.post_render_combo)

        self.play_sound = QCheckBox("Play notification sound")
        self.play_sound.setChecked(settings.get("play_sound_on_complete", True))
        form.addRow(self.play_sound)

        self.desktop_notif = QCheckBox("Show desktop notification")
        self.desktop_notif.setChecked(settings.get("show_desktop_notification", True))
        form.addRow(self.desktop_notif)

        self.open_output = QCheckBox("Open output folder when finished")
        self.open_output.setChecked(settings.get("open_output_on_complete", False))
        form.addRow(self.open_output)

        self.autosave_queue = QCheckBox("Autosave queue continuously")
        self.autosave_queue.setChecked(settings.get("autosave_queue", True))
        form.addRow(self.autosave_queue)

        self.recover_crash = QCheckBox("Recover queue after a crash")
        self.recover_crash.setChecked(settings.get("recover_crashed_queue", True))
        form.addRow(self.recover_crash)

        self.require_gpu = QCheckBox("Require GPU Rendering")
        self.require_gpu.setChecked(settings.get("require_gpu_rendering", False))
        self.require_gpu.setToolTip(
            "When enabled, TRZX will refuse to start a render (with a clear error) "
            "instead of ever silently falling back to CPU - for any job, in either "
            "render mode. Applies whenever a job would otherwise render on CPU "
            "because no compatible GPU (OptiX/CUDA/HIP/oneAPI/Metal) is available, "
            "or because a job explicitly requests CPU."
        )
        form.addRow(self.require_gpu)

        layout.addLayout(form)
        layout.addWidget(QLabel(f"{APP_NAME}  •  v{APP_VERSION}"))

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._save_and_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _save_and_accept(self):
        settings.update({
            "theme": self.theme_combo.currentData(),
            "default_render_mode": self.default_render_mode_combo.currentData(),
            "post_render_action": self.post_render_combo.currentText(),
            "play_sound_on_complete": self.play_sound.isChecked(),
            "show_desktop_notification": self.desktop_notif.isChecked(),
            "open_output_on_complete": self.open_output.isChecked(),
            "autosave_queue": self.autosave_queue.isChecked(),
            "recover_crashed_queue": self.recover_crash.isChecked(),
            "require_gpu_rendering": self.require_gpu.isChecked(),
        })
        self.accept()
