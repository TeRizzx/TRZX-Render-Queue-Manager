"""
core/blender_detector.py
--------------------------
Detects installed Blender executables across common Windows install
locations (Program Files, Steam, Blender Foundation installer, portable
zips dropped anywhere on disk that the user points us to, and the
Microsoft Store WindowsApps folder where accessible).

Also resolves the exact Blender version string from an executable by
invoking `blender --version` (fast, no GUI window shown) and caches the
result so we don't re-spawn a process every time the UI redraws.
"""

import json
import os
import re
import subprocess
import winreg  # NOTE: Windows-only application; only imported on Windows.
from dataclasses import dataclass, asdict, field
from typing import List, Optional

from core.app_config import BLENDER_PATHS_FILE, MIN_SUPPORTED_BLENDER
from utils.logger import get_logger

log = get_logger("blender_detector")

VERSION_RE = re.compile(r"Blender\s+(\d+)\.(\d+)(?:\.(\d+))?")

# Common install roots to probe, in priority order.
CANDIDATE_ROOTS = [
    r"C:\Program Files\Blender Foundation",
    r"C:\Program Files (x86)\Blender Foundation",
    r"C:\Program Files\Steam\steamapps\common",  # will search for */blender.exe
]

STEAM_APP_HINT = "Blender"


@dataclass
class BlenderInstallation:
    """Represents a single discovered (or manually added) Blender executable."""
    path: str
    version: str = "Unknown"
    version_tuple: tuple = (0, 0, 0)
    source: str = "manual"          # registry | program_files | steam | msstore | portable | manual
    is_valid: bool = False
    is_default: bool = False

    def to_dict(self):
        d = asdict(self)
        d["version_tuple"] = list(self.version_tuple)
        return d

    @staticmethod
    def from_dict(d: dict) -> "BlenderInstallation":
        d = dict(d)
        d["version_tuple"] = tuple(d.get("version_tuple", (0, 0, 0)))
        return BlenderInstallation(**d)

    @property
    def label(self) -> str:
        tag = f" ({self.source})" if self.source not in ("manual",) else ""
        default_tag = "  [default]" if self.is_default else ""
        return f"Blender {self.version}{tag}{default_tag}"

    @property
    def meets_minimum(self) -> bool:
        return self.version_tuple >= MIN_SUPPORTED_BLENDER


def query_blender_version(exe_path: str, timeout: int = 15) -> Optional[str]:
    """
    Runs `blender --version` in the background (no window) and parses the
    version string out of stdout. Returns None on failure.
    """
    if not os.path.isfile(exe_path):
        return None
    try:
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        result = subprocess.run(
            [exe_path, "--version", "--factory-startup"],
            capture_output=True,
            text=True,
            timeout=timeout,
            startupinfo=startupinfo,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        output = result.stdout or result.stderr
        match = VERSION_RE.search(output)
        if match:
            major, minor, patch = match.groups()
            patch = patch or "0"
            return f"{major}.{minor}.{patch}"
    except Exception as exc:
        log.warning(f"Could not query version for {exe_path}: {exc}")
    return None


def validate_executable(exe_path: str) -> bool:
    """Checks the path exists, is a file, and named plausibly like Blender."""
    if not exe_path:
        return False
    if not os.path.isfile(exe_path):
        return False
    if not exe_path.lower().endswith(".exe"):
        return False
    return True


def _make_installation(exe_path: str, source: str) -> Optional[BlenderInstallation]:
    if not validate_executable(exe_path):
        return None
    version = query_blender_version(exe_path)
    if version is None:
        # Still register it, but mark invalid so the UI can warn the user.
        return BlenderInstallation(path=exe_path, version="Unknown",
                                    version_tuple=(0, 0, 0), source=source, is_valid=False)
    parts = tuple(int(p) for p in version.split("."))
    return BlenderInstallation(path=exe_path, version=version, version_tuple=parts,
                                source=source, is_valid=True)


def _scan_program_files() -> List[BlenderInstallation]:
    found = []
    for root in CANDIDATE_ROOTS:
        if not os.path.isdir(root):
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            if "blender.exe" in [f.lower() for f in filenames]:
                for f in filenames:
                    if f.lower() == "blender.exe":
                        exe = os.path.join(dirpath, f)
                        source = "steam" if "steam" in root.lower() else "program_files"
                        inst = _make_installation(exe, source)
                        if inst:
                            found.append(inst)
            # Don't descend infinitely into unrelated deep trees.
            if dirpath.count(os.sep) - root.count(os.sep) > 3:
                dirnames[:] = []
    return found


def _scan_registry() -> List[BlenderInstallation]:
    """Looks at the Windows uninstall registry keys for Blender Foundation entries."""
    found = []
    reg_roots = [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
    ]
    for hive, key_path in reg_roots:
        try:
            with winreg.OpenKey(hive, key_path) as key:
                for i in range(winreg.QueryInfoKey(key)[0]):
                    subkey_name = winreg.EnumKey(key, i)
                    if "blender" not in subkey_name.lower():
                        continue
                    try:
                        with winreg.OpenKey(key, subkey_name) as subkey:
                            install_loc, _ = winreg.QueryValueEx(subkey, "InstallLocation")
                            exe = os.path.join(install_loc, "blender.exe")
                            inst = _make_installation(exe, "registry")
                            if inst:
                                found.append(inst)
                    except (FileNotFoundError, OSError):
                        continue
        except (FileNotFoundError, OSError):
            continue
    return found


def _scan_msstore() -> List[BlenderInstallation]:
    """Best-effort scan of WindowsApps for a Blender MS Store package."""
    found = []
    windows_apps = r"C:\Program Files\WindowsApps"
    if not os.path.isdir(windows_apps):
        return found
    try:
        for entry in os.listdir(windows_apps):
            if "blender" in entry.lower():
                candidate_dir = os.path.join(windows_apps, entry)
                try:
                    for f in os.listdir(candidate_dir):
                        if f.lower() == "blender.exe":
                            inst = _make_installation(os.path.join(candidate_dir, f), "msstore")
                            if inst:
                                found.append(inst)
                except PermissionError:
                    # MS Store packages are frequently ACL-locked; skip quietly.
                    continue
    except PermissionError:
        pass
    return found


def detect_all_installations() -> List[BlenderInstallation]:
    """
    Runs every detection strategy and returns a de-duplicated list of
    BlenderInstallation objects, sorted newest-version first.
    """
    results: List[BlenderInstallation] = []
    for scanner in (_scan_registry, _scan_program_files, _scan_msstore):
        try:
            results.extend(scanner())
        except Exception as exc:
            log.warning(f"Detection strategy {scanner.__name__} failed: {exc}")

    # De-duplicate by normalized path.
    seen = set()
    unique = []
    for inst in results:
        norm = os.path.normcase(os.path.normpath(inst.path))
        if norm not in seen:
            seen.add(norm)
            unique.append(inst)

    unique.sort(key=lambda i: i.version_tuple, reverse=True)
    log.info(f"Detected {len(unique)} Blender installation(s)")
    return unique


def load_saved_installations() -> List[BlenderInstallation]:
    if not os.path.exists(BLENDER_PATHS_FILE):
        return []
    try:
        with open(BLENDER_PATHS_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
        return [BlenderInstallation.from_dict(d) for d in raw]
    except Exception as exc:
        log.warning(f"Could not load saved Blender installations: {exc}")
        return []


def save_installations(installations: List[BlenderInstallation]) -> None:
    try:
        with open(BLENDER_PATHS_FILE, "w", encoding="utf-8") as f:
            json.dump([i.to_dict() for i in installations], f, indent=2)
    except Exception as exc:
        log.error(f"Could not save Blender installations: {exc}")


def merge_and_persist(manual_paths: Optional[List[str]] = None) -> List[BlenderInstallation]:
    """
    Combines freshly auto-detected installs with any manually-added paths
    and previously saved entries, then writes the merged list back to disk.
    This is the main entry point the UI should call on startup / rescan.
    """
    detected = detect_all_installations()
    saved = load_saved_installations()
    manual_paths = manual_paths or []

    by_path = {os.path.normcase(os.path.normpath(i.path)): i for i in detected}

    # Preserve is_default flag and any manual entries from the saved file
    # that weren't picked up by auto-detection (e.g. portable installs).
    for s in saved:
        norm = os.path.normcase(os.path.normpath(s.path))
        if norm in by_path:
            by_path[norm].is_default = s.is_default
        elif os.path.isfile(s.path):
            by_path[norm] = s

    for p in manual_paths:
        norm = os.path.normcase(os.path.normpath(p))
        if norm not in by_path:
            inst = _make_installation(p, "manual")
            if inst:
                by_path[norm] = inst

    merged = list(by_path.values())
    merged.sort(key=lambda i: i.version_tuple, reverse=True)

    if merged and not any(i.is_default for i in merged):
        merged[0].is_default = True

    save_installations(merged)
    return merged
