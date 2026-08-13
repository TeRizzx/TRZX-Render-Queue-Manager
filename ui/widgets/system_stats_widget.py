"""
ui/widgets/system_stats_widget.py
------------------------------------
Compact status-bar / sidebar widget showing live CPU, GPU, RAM, VRAM and
Disk usage bars, fed by utils.system_monitor.SystemMonitor.
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget, QHBoxLayout, QVBoxLayout, QLabel, QProgressBar

from utils.system_monitor import SystemStats


class _StatBar(QWidget):
    def __init__(self, label: str, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        layout.setSpacing(2)

        self.label = QLabel(label)
        self.label.setStyleSheet("font-size: 10px; color: #a3a3a8;")
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setTextVisible(True)
        self.bar.setFixedHeight(12)
        self.bar.setFormat("%p%")

        layout.addWidget(self.label)
        layout.addWidget(self.bar)

    def set_value(self, percent, suffix: str = ""):
        if percent is None:
            self.bar.setValue(0)
            self.bar.setFormat("N/A")
            self.setEnabled(False)
        else:
            self.setEnabled(True)
            self.bar.setValue(int(percent))
            self.bar.setFormat(f"%p%{suffix}")


class SystemStatsWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(10)

        self.cpu_bar = _StatBar("CPU")
        self.ram_bar = _StatBar("RAM")
        self.gpu_bar = _StatBar("GPU")
        self.vram_bar = _StatBar("VRAM")
        self.disk_bar = _StatBar("DISK")

        for w in (self.cpu_bar, self.ram_bar, self.gpu_bar, self.vram_bar, self.disk_bar):
            w.setFixedWidth(90)
            layout.addWidget(w)

        layout.addStretch()

    def update_stats(self, stats: SystemStats):
        self.cpu_bar.set_value(stats.cpu_percent)
        self.ram_bar.set_value(stats.ram_percent)
        self.gpu_bar.set_value(stats.gpu_percent)
        self.vram_bar.set_value(stats.vram_percent)
        self.disk_bar.set_value(stats.disk_percent)
