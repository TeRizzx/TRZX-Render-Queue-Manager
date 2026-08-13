"""
ui/dialogs/mobile_companion_dialog.py
--------------------------------------
The desktop-side UI for the read-only "Mobile Companion" feature. Lets the
user generate a 6-digit pairing code for the TRZX Companion Android app,
see which phones are currently paired/connected, and revoke a device.

This dialog only ever calls read/generate/revoke methods on PairingManager
and CompanionServer (core/mobile_companion.py) - it has no control-plane
vocabulary of its own, matching the read-only contract described there.
"""

import socket

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QListWidget, QListWidgetItem, QWidget, QFrame, QMessageBox,
)

from core.mobile_companion import PairingManager, CompanionServer, DEFAULT_PORT


def _local_ip() -> str:
    """Best-effort LAN IP guess for the "Server Address" hint shown to the
    user - never sent anywhere, purely a copy/paste convenience."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


class MobileCompanionDialog(QDialog):
    def __init__(self, pairing: PairingManager, server: CompanionServer, parent=None):
        super().__init__(parent)
        self.pairing = pairing
        self.server = server
        self.setWindowTitle("Mobile Companion")
        self.setMinimumSize(460, 480)

        layout = QVBoxLayout(self)

        intro = QLabel(
            "Monitor this render queue from your phone with the read-only "
            "TRZX Companion Android app. It can view status only - it can "
            "never start, stop, pause, or edit anything here."
        )
        intro.setWordWrap(True)
        layout.addWidget(intro)

        addr_row = QHBoxLayout()
        addr_row.addWidget(QLabel("Server Address:"))
        self.address_label = QLabel(f"{_local_ip()}:{self.server.port or DEFAULT_PORT}")
        self.address_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        addr_row.addWidget(self.address_label)
        addr_row.addStretch()
        layout.addLayout(addr_row)

        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.HLine)
        layout.addWidget(divider)

        # -- pairing code -------------------------------------------------
        code_title = QLabel("Connection Code")
        code_title.setObjectName("sectionLabel")
        layout.addWidget(code_title)

        self.code_label = QLabel("No active code")
        self.code_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.code_label.setStyleSheet("font-size: 28px; font-weight: 700; letter-spacing: 6px;")
        layout.addWidget(self.code_label)

        self.code_hint_label = QLabel(" ")
        self.code_hint_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.code_hint_label)

        generate_btn = QPushButton("Generate New Code")
        generate_btn.setObjectName("accentButton")
        generate_btn.clicked.connect(self._on_generate_code)
        layout.addWidget(generate_btn)

        divider2 = QFrame()
        divider2.setFrameShape(QFrame.Shape.HLine)
        layout.addWidget(divider2)

        # -- paired devices -------------------------------------------------
        devices_title = QLabel("Paired Devices")
        devices_title.setObjectName("sectionLabel")
        layout.addWidget(devices_title)

        self.device_list = QListWidget()
        layout.addWidget(self.device_list)

        forget_btn = QPushButton("Forget Selected Device")
        forget_btn.clicked.connect(self._on_forget_selected)
        layout.addWidget(forget_btn)

        close_row = QHBoxLayout()
        close_row.addStretch()
        close_btn = QPushButton("Done")
        close_btn.clicked.connect(self.accept)
        close_row.addWidget(close_btn)
        layout.addLayout(close_row)

        # -- live updates -------------------------------------------------
        self.server.device_connected.connect(lambda _id: self._refresh_devices())
        self.server.device_disconnected.connect(lambda _id: self._refresh_devices())

        self._countdown_timer = QTimer(self)
        self._countdown_timer.setInterval(1000)
        self._countdown_timer.timeout.connect(self._tick_code_countdown)
        self._countdown_timer.start()

        self._refresh_devices()
        self._tick_code_countdown()

    # ------------------------------------------------------------------
    def _on_generate_code(self):
        code = self.pairing.generate_code()
        self.code_label.setText(" ".join(code))
        self._tick_code_countdown()

    def _tick_code_countdown(self):
        status = self.pairing.code_status()
        if status is None:
            self.code_label.setText("No active code")
            self.code_hint_label.setText(" ")
            return
        self.code_label.setText(" ".join(status["code"]))
        self.code_hint_label.setText(f"Expires in {status['seconds_left']}s")

    def _refresh_devices(self):
        self.device_list.clear()
        for device in self.pairing.list_devices():
            state = "Connected" if device.device_id in self.server.connected_device_ids else "Not connected"
            item = QListWidgetItem(f"{device.name}  \u2014  {state}")
            item.setData(Qt.ItemDataRole.UserRole, device.device_id)
            self.device_list.addItem(item)

    def _on_forget_selected(self):
        item = self.device_list.currentItem()
        if item is None:
            return
        device_id = item.data(Qt.ItemDataRole.UserRole)
        reply = QMessageBox.question(
            self, "Forget Device",
            "This device will need a new connection code to pair again. Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self.server.disconnect_device_now(device_id)
        self.pairing.disconnect_device(device_id)
        self._refresh_devices()

    def closeEvent(self, event):
        self._countdown_timer.stop()
        super().closeEvent(event)
