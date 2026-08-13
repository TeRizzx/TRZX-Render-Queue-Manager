"""
ui/dialogs/blender_manager_dialog.py
---------------------------------------
Lets the user view all detected Blender installations, rescan, manually
browse for a portable/custom blender.exe, and set the default version
used for newly added jobs.
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QListWidget, QListWidgetItem,
    QPushButton, QLabel, QFileDialog, QMessageBox
)

from core.blender_detector import (
    BlenderInstallation, merge_and_persist, save_installations, MIN_SUPPORTED_BLENDER
)


class BlenderManagerDialog(QDialog):
    def __init__(self, installations: list, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Blender Installations")
        self.setMinimumSize(520, 420)
        self.installations = list(installations)

        layout = QVBoxLayout(self)

        info = QLabel(
            "Detected Blender installations (Registry, Program Files, Steam, MS Store). "
            "You can also browse for a portable or custom blender.exe below."
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        self.list_widget = QListWidget()
        layout.addWidget(self.list_widget)
        self._populate_list()

        btn_row = QHBoxLayout()
        rescan_btn = QPushButton("Rescan")
        rescan_btn.clicked.connect(self._rescan)
        browse_btn = QPushButton("Browse for blender.exe...")
        browse_btn.clicked.connect(self._browse)
        default_btn = QPushButton("Set as Default")
        default_btn.clicked.connect(self._set_default)
        remove_btn = QPushButton("Remove")
        remove_btn.clicked.connect(self._remove_selected)

        btn_row.addWidget(rescan_btn)
        btn_row.addWidget(browse_btn)
        btn_row.addWidget(default_btn)
        btn_row.addWidget(remove_btn)
        layout.addLayout(btn_row)

        close_row = QHBoxLayout()
        close_row.addStretch()
        close_btn = QPushButton("Done")
        close_btn.setObjectName("accentButton")
        close_btn.clicked.connect(self.accept)
        close_row.addWidget(close_btn)
        layout.addLayout(close_row)

    def _populate_list(self):
        self.list_widget.clear()
        for inst in self.installations:
            text = inst.label
            if not inst.meets_minimum and inst.is_valid:
                text += f"  ⚠ below minimum supported {'.'.join(map(str, MIN_SUPPORTED_BLENDER))}"
            if not inst.is_valid:
                text += "  ⚠ could not verify version"
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, inst)
            self.list_widget.addItem(item)

    def _rescan(self):
        self.installations = merge_and_persist()
        self._populate_list()

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select blender.exe", "", "Blender Executable (blender.exe)")
        if path:
            self.installations = merge_and_persist(manual_paths=[path])
            self._populate_list()

    def _selected_installation(self) -> BlenderInstallation:
        item = self.list_widget.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _set_default(self):
        selected = self._selected_installation()
        if not selected:
            QMessageBox.information(self, "No Selection", "Select an installation first.")
            return
        for inst in self.installations:
            inst.is_default = (inst.path == selected.path)
        save_installations(self.installations)
        self._populate_list()

    def _remove_selected(self):
        selected = self._selected_installation()
        if not selected:
            return
        self.installations = [i for i in self.installations if i.path != selected.path]
        save_installations(self.installations)
        self._populate_list()

    def get_default_installation(self):
        return next((i for i in self.installations if i.is_default), None)
