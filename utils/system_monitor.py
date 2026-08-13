"""
utils/system_monitor.py
--------------------------
Polls system resource usage (CPU, RAM, Disk always; GPU/VRAM best-effort)
on a background QThread and emits a signal the UI's status widgets bind to.

GPU/VRAM usage uses NVML (NVIDIA) when available via the optional
`pynvml` package; on systems without it (or non-NVIDIA GPUs) those values
degrade gracefully to None so the UI can show "N/A" instead of crashing.
"""

import shutil
import time
from dataclasses import dataclass
from typing import Optional

import psutil
from PySide6.QtCore import QThread, Signal

from utils.logger import get_logger

log = get_logger("system_monitor")

try:
    import pynvml
    pynvml.nvmlInit()
    _NVML_AVAILABLE = True
except Exception:
    _NVML_AVAILABLE = False


@dataclass
class SystemStats:
    cpu_percent: float = 0.0
    ram_percent: float = 0.0
    ram_used_gb: float = 0.0
    ram_total_gb: float = 0.0
    disk_percent: float = 0.0
    disk_free_gb: float = 0.0
    gpu_percent: Optional[float] = None
    vram_percent: Optional[float] = None
    vram_used_gb: Optional[float] = None
    vram_total_gb: Optional[float] = None
    gpu_name: Optional[str] = None


def _read_gpu_stats() -> tuple:
    if not _NVML_AVAILABLE:
        return None, None, None, None, None
    try:
        handle = pynvml.nvmlDeviceGetHandleByIndex(0)
        util = pynvml.nvmlDeviceGetUtilizationRates(handle)
        mem = pynvml.nvmlDeviceGetMemoryInfo(handle)
        name = pynvml.nvmlDeviceGetName(handle)
        if isinstance(name, bytes):
            name = name.decode("utf-8", errors="ignore")
        vram_used_gb = mem.used / (1024 ** 3)
        vram_total_gb = mem.total / (1024 ** 3)
        vram_percent = (mem.used / mem.total) * 100 if mem.total else None
        return float(util.gpu), vram_percent, vram_used_gb, vram_total_gb, name
    except Exception as exc:
        log.debug(f"NVML read failed: {exc}")
        return None, None, None, None, None


class SystemMonitor(QThread):
    """Background poller. Emits `stats_updated(SystemStats)` roughly once per second."""

    stats_updated = Signal(object)

    def __init__(self, poll_interval: float = 1.0, watch_path: str = "C:\\", parent=None):
        super().__init__(parent)
        self.poll_interval = poll_interval
        self.watch_path = watch_path
        self._running = True

    def stop(self):
        self._running = False

    def run(self):
        # Prime psutil's internal CPU sample so the first reading isn't 0.0.
        psutil.cpu_percent(interval=None)
        while self._running:
            try:
                vm = psutil.virtual_memory()
                disk = shutil.disk_usage(self.watch_path)

                gpu_pct, vram_pct, vram_used, vram_total, gpu_name = _read_gpu_stats()

                stats = SystemStats(
                    cpu_percent=psutil.cpu_percent(interval=None),
                    ram_percent=vm.percent,
                    ram_used_gb=vm.used / (1024 ** 3),
                    ram_total_gb=vm.total / (1024 ** 3),
                    disk_percent=(disk.used / disk.total) * 100,
                    disk_free_gb=disk.free / (1024 ** 3),
                    gpu_percent=gpu_pct,
                    vram_percent=vram_pct,
                    vram_used_gb=vram_used,
                    vram_total_gb=vram_total,
                    gpu_name=gpu_name,
                )
                self.stats_updated.emit(stats)
            except Exception as exc:
                log.warning(f"System monitor read failed: {exc}")

            time.sleep(self.poll_interval)
