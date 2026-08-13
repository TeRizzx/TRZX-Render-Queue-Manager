"""
diagnostics/blend_inspector.py
---------------------------------
Deep .blend file inspection for Queue Diagnostics: opens the file inside
a background Blender process (same QProcess + nested QEventLoop pattern
used by render/gpu_detector.py) and reports back whether the scene loads
cleanly, whether a camera / scene / view layer exist, the active render
engine, and every externally-referenced file (textures, linked
libraries, geometry/simulation caches, Alembic/USD caches, and any other
external reference) that is missing on disk.

Why a background Blender process instead of parsing the .blend file
ourselves: .blend is a versioned, engine-internal binary format with no
stable public parser. Blender itself is the only reliable way to know
whether a file will actually open and render, so diagnostics defers to
it the same way the render pipeline and GPU detector already do.
"""

import json
import os
import tempfile
from dataclasses import dataclass, field
from typing import List, Optional

from PySide6.QtCore import QEventLoop, QProcess, QTimer

from utils.logger import get_logger

log = get_logger("blend_inspector")

_MARKER = "TRZX_BLEND_DIAG:"

_INSPECT_SCRIPT = r"""
import bpy
import json
import os
import sys

result = {
    "opened": False,
    "open_error": None,
    "scene_exists": False,
    "camera_exists": False,
    "view_layer_exists": False,
    "engine": None,
    "frame_start": None,
    "frame_end": None,
    "missing_textures": [],
    "missing_libraries": [],
    "missing_geometry_caches": [],
    "missing_simulation_caches": [],
    "missing_alembic_usd": [],
    "missing_external_refs": [],
}

BLEND_PATH = sys.argv[sys.argv.index("--") + 1]

try:
    bpy.ops.wm.open_mainfile(filepath=BLEND_PATH)
    result["opened"] = True
except Exception as e:
    result["open_error"] = str(e)

if result["opened"]:
    scene = bpy.context.scene
    result["scene_exists"] = scene is not None
    if scene is not None:
        result["camera_exists"] = scene.camera is not None
        result["view_layer_exists"] = len(scene.view_layers) > 0
        result["engine"] = scene.render.engine
        result["frame_start"] = scene.frame_start
        result["frame_end"] = scene.frame_end

    try:
        referenced = bpy.utils.blend_paths(absolute=True, packed=False, local=False)
    except Exception:
        referenced = []

    IMAGE_EXT = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".exr", ".bmp", ".tga", ".hdr", ".webp"}
    CACHE_EXT = {".bphys", ".pc2", ".vdb", ".bobj.gz"}
    SIM_EXT = {".sim"}
    ALEMBIC_USD_EXT = {".abc", ".usd", ".usda", ".usdc", ".usdz"}

    seen = set()
    for raw_path in referenced:
        if raw_path in seen:
            continue
        seen.add(raw_path)
        if os.path.exists(raw_path):
            continue
        ext = os.path.splitext(raw_path)[1].lower()
        if ext in ALEMBIC_USD_EXT:
            result["missing_alembic_usd"].append(raw_path)
        elif ext in CACHE_EXT or ext in SIM_EXT:
            result["missing_simulation_caches"].append(raw_path)
        elif ext == ".blend":
            result["missing_libraries"].append(raw_path)
        elif ext in IMAGE_EXT:
            result["missing_textures"].append(raw_path)
        else:
            result["missing_external_refs"].append(raw_path)

    # Geometry caches specifically (Mesh Cache / Cache File modifiers),
    # separate from the generic point-cache sweep above.
    try:
        for obj in bpy.data.objects:
            for mod in obj.modifiers:
                if mod.type in ("MESH_CACHE",) and getattr(mod, "filepath", ""):
                    fp = bpy.path.abspath(mod.filepath)
                    if not os.path.exists(fp) and fp not in result["missing_geometry_caches"]:
                        result["missing_geometry_caches"].append(fp)
    except Exception:
        pass

print({marker!r} + json.dumps(result))
""".replace("{marker!r}", repr(_MARKER))


def _write_script() -> str:
    tmp_dir = os.path.join(tempfile.gettempdir(), "trzx_render_queue")
    os.makedirs(tmp_dir, exist_ok=True)
    script_path = os.path.join(tmp_dir, "blend_diagnose.py")
    with open(script_path, "w", encoding="utf-8") as f:
        f.write(_INSPECT_SCRIPT)
    return script_path


@dataclass
class BlendInspectionResult:
    opened: bool = False
    open_error: Optional[str] = None
    scene_exists: bool = False
    camera_exists: bool = False
    view_layer_exists: bool = False
    engine: Optional[str] = None
    frame_start: Optional[int] = None
    frame_end: Optional[int] = None
    missing_textures: List[str] = field(default_factory=list)
    missing_libraries: List[str] = field(default_factory=list)
    missing_geometry_caches: List[str] = field(default_factory=list)
    missing_simulation_caches: List[str] = field(default_factory=list)
    missing_alembic_usd: List[str] = field(default_factory=list)
    missing_external_refs: List[str] = field(default_factory=list)
    timed_out: bool = False
    process_error: Optional[str] = None


def inspect_blend_file(blender_exe: str, blend_path: str, timeout_ms: int = 45000) -> BlendInspectionResult:
    """
    Opens `blend_path` inside a background `blender_exe` process and
    returns everything Queue Diagnostics needs to know about scene
    integrity and missing linked assets.

    Uses a nested QEventLoop (like gpu_detector.detect_gpu_devices) so it
    can be called from the main thread during a diagnostics run without
    freezing the UI entirely.
    """
    if not blender_exe or not os.path.isfile(blender_exe):
        return BlendInspectionResult(process_error="No valid Blender executable to inspect this file with.")
    if not blend_path or not os.path.isfile(blend_path):
        return BlendInspectionResult(process_error="Blend file does not exist.")

    script_path = _write_script()
    process = QProcess()
    process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
    if os.name == "nt":
        try:
            def _hide_console(args):
                args.flags |= 0x08000000  # CREATE_NO_WINDOW
            process.setCreateProcessArgumentsModifier(_hide_console)
        except Exception:
            pass

    args = ["-b", "--factory-startup", "--python", script_path, "--", blend_path]
    process.start(blender_exe, args)

    if not process.waitForStarted(5000):
        _cleanup(script_path)
        return BlendInspectionResult(process_error="Blender process failed to start.")

    loop = QEventLoop()
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(loop.quit)
    process.finished.connect(loop.quit)
    timer.start(timeout_ms)
    loop.exec()

    timed_out = process.state() != QProcess.ProcessState.NotRunning
    if timed_out:
        log.warning(f"Blend inspection timed out for {blend_path}; killing detector process")
        process.kill()
        process.waitForFinished(2000)

    output = bytes(process.readAllStandardOutput()).decode("utf-8", errors="replace")
    _cleanup(script_path)

    if timed_out:
        return BlendInspectionResult(timed_out=True, process_error="Inspection timed out (very large scene?).")

    for line in output.splitlines():
        if line.startswith(_MARKER):
            try:
                data = json.loads(line[len(_MARKER):])
                return BlendInspectionResult(
                    opened=data.get("opened", False),
                    open_error=data.get("open_error"),
                    scene_exists=data.get("scene_exists", False),
                    camera_exists=data.get("camera_exists", False),
                    view_layer_exists=data.get("view_layer_exists", False),
                    engine=data.get("engine"),
                    frame_start=data.get("frame_start"),
                    frame_end=data.get("frame_end"),
                    missing_textures=data.get("missing_textures", []),
                    missing_libraries=data.get("missing_libraries", []),
                    missing_geometry_caches=data.get("missing_geometry_caches", []),
                    missing_simulation_caches=data.get("missing_simulation_caches", []),
                    missing_alembic_usd=data.get("missing_alembic_usd", []),
                    missing_external_refs=data.get("missing_external_refs", []),
                )
            except Exception as exc:
                log.warning(f"Could not parse blend inspection output: {exc}")
                return BlendInspectionResult(process_error=f"Could not parse inspection output: {exc}")

    return BlendInspectionResult(process_error="Blender produced no diagnostic output (crashed or exited early).")


def _cleanup(script_path: str):
    try:
        if os.path.exists(script_path):
            os.remove(script_path)
    except Exception:
        pass
