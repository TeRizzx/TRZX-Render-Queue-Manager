"""
render/script_builder.py
--------------------------
Builds a temporary Python driver script that is passed to Blender via
`--python <script>`. This is how we apply per-job render settings (engine,
device, samples, denoising, resolution, output format, etc.) without
needing to hand-edit the user's .blend file on disk.

Blender is invoked as:
    blender.exe --factory-startup -b "<file.blend>" --python "<generated_script.py>" -a
(or -f <frame> for single-frame jobs)

Keeping this as a separate generated script (rather than many --python-expr
flags) makes the command line short, debuggable, and easy to log verbatim.

--- CRITICAL: why every render must restore GPU compute-device state ------

Blender launches with `--factory-startup` (see render_engine.py for why:
it stops third-party add-ons' viewport draw handlers from crashing
headless renders). That flag resets Blender's *user preferences* - and
that is where "which physical GPU(s) Cycles is allowed to use" lives
(Edit > Preferences > System > enabling specific CUDA/OptiX/HIP/oneAPI/
Metal devices). That enabled-device list is **not** stored inside the .blend
file. The .blend file only stores the *choice* of CPU vs GPU
(`scene.cycles.device`), never which physical device to use for GPU.

So without compensating for it, a .blend file saved with
`scene.cycles.device == 'GPU'` would silently render on CPU every time
it goes through TRZX - because factory-startup starts from zero enabled
GPU devices, even though the exact same file renders on GPU perfectly
fine when opened normally in Blender (where the user's real preferences,
with their GPU(s) already enabled, are loaded as usual). This was
previously only compensated for in "Global Render Settings" mode (which
explicitly forces `scene.cycles.device`); "Use Blend File Render
Settings" mode did nothing at all, so it always silently fell back to
CPU on any machine.

The fix: every generated script, in EITHER mode, re-enables whichever
GPU backend `render.gpu_detector.resolve_effective_device()` found
available on this machine (the same result Blender would offer in its
own Preferences UI). This is a restoration of Blender's own environment,
not an override of the user's file:
  - In "Use Blend File Render Settings" mode we ONLY enable hardware -
    `scene.cycles.device` itself is left exactly as saved in the file.
  - In "Global Render Settings" mode we additionally set
    `scene.cycles.device` per the job's own device setting, as before.
If no GPU backend is available at all, nothing is enabled and Blender
behaves exactly as it would on this same machine without TRZX - i.e.
CPU, for a real (not TRZX-caused) reason that gets logged clearly.
----------------------------------------------------------------------
"""

import os
import tempfile
import textwrap
from typing import Optional

from render.render_settings import RenderSettings

# Printed by the generated script as the last thing before rendering
# starts, as a single JSON line render_engine.py can parse out of
# Blender's stdout to log full device/engine diagnostics and to detect
# (and surface, never silently) a GPU-requested-but-unavailable case.
DEBUG_MARKER = "###TRZX_RENDER_DEBUG###"


def _device_restore_block(capability_backend: Optional[str], capability_note: Optional[str]) -> str:
    """
    Shared fragment (used by BOTH render modes) that re-enables whichever
    GPU backend is actually available on this machine, compensating for
    --factory-startup resetting Blender's user preferences. See the
    module docstring for why this is necessary and why it is not an
    "override" of anything the user configured.

    `capability_backend` is one of CUDA/OPTIX/HIP/ONEAPI/METAL, or None if
    no usable GPU compute device was found on this machine at all.
    """
    backend_repr = repr(capability_backend) if capability_backend else "None"
    note_repr = repr(capability_note) if capability_note else "None"
    return f"""
# ---------------- Restore Blender's own GPU preferences ----------------
# (compensates for --factory-startup resetting enabled compute devices -
# see script_builder.py module docstring)
_trzx_capability_backend = {backend_repr}
_trzx_capability_note = {note_repr}
_trzx_active_devices = []
try:
    _trzx_cycles_prefs = bpy.context.preferences.addons['cycles'].preferences
    if _trzx_capability_backend:
        _trzx_cycles_prefs.compute_device_type = _trzx_capability_backend
        _trzx_cycles_prefs.get_devices()
        for _d in _trzx_cycles_prefs.devices:
            _d.use = (_d.type == _trzx_capability_backend)
            if _d.use:
                _trzx_active_devices.append(_d.name)
    else:
        _trzx_cycles_prefs.compute_device_type = 'NONE'
        if _trzx_capability_note:
            print(f"[TRZX] {{_trzx_capability_note}}")
except Exception as e:
    print(f"[TRZX] Could not restore GPU compute-device preferences: {{e}}")
"""


def _debug_print_block(render_mode: str, blender_exe: str, blender_version: str,
                        settings_overridden: bool) -> str:
    """
    Shared fragment (used by BOTH render modes) that prints a single JSON
    debug line, right before the render is triggered, showing exactly
    what device Blender is about to render with and why.
    """
    return f"""
# ---------------- TRZX debug snapshot (printed just before render) -----
_trzx_debug = {{
    "blender_exe": {blender_exe!r},
    "blender_version": {blender_version!r},
    "render_mode": {render_mode!r},
    "render_engine": scene.render.engine,
    "compute_device_type": _trzx_capability_backend or "NONE",
    "gpu_backend": _trzx_capability_backend,
    "active_devices": _trzx_active_devices,
    "capability_note": _trzx_capability_note,
    "settings_overridden": {settings_overridden!r},
    "device_capability_restored": bool(_trzx_capability_backend),
}}
try:
    _trzx_debug["cycles_device"] = scene.cycles.device
except Exception:
    _trzx_debug["cycles_device"] = None

if _trzx_debug["render_engine"] == "CYCLES" and _trzx_debug["cycles_device"] == "GPU":
    if _trzx_active_devices:
        _trzx_debug["final_device"] = _trzx_debug["gpu_backend"] + ": " + ", ".join(_trzx_active_devices)
    else:
        _trzx_debug["final_device"] = "CPU (scene requests GPU but no compute device is enabled/available)"
else:
    _trzx_debug["final_device"] = _trzx_debug["cycles_device"] or "CPU"

print({DEBUG_MARKER!r} + json.dumps(_trzx_debug))
"""


def build_driver_script(settings: RenderSettings, job_output_path: str,
                         effective_device: Optional[str] = None,
                         blender_exe: str = "", blender_version: str = "Unknown",
                         capability_note: Optional[str] = None) -> str:
    """
    Generates the contents of the Python script Blender will execute
    before rendering. Returns the script source as a string.

    `effective_device` is the GPU backend (CUDA/OPTIX/HIP/ONEAPI/METAL) that
    render.gpu_detector.resolve_effective_device() found available on
    this machine, or "CPU"/None if none was found. It is used in BOTH
    render modes to restore Blender's own GPU compute-device
    preferences (see module docstring). In "Global Render Settings"
    mode it is additionally used to set `scene.cycles.device` per the
    job's own device setting, exactly as before.

    `capability_note` is a human-readable reason to log when no GPU
    backend was available (e.g. "no compatible GPU render device was
    detected"), so a CPU fallback is never silent.
    """
    capability_backend = effective_device if effective_device in ("CUDA", "OPTIX", "HIP", "ONEAPI", "METAL") else None

    if settings.uses_blend_file_settings():
        # ------------------------------------------------------------
        # Mode 2: Use Blend File Render Settings.
        # TRZX applies NOTHING to engine, device choice, samples,
        # resolution, output path/format, color management, denoising,
        # motion blur, compositor, sequencer, view layer, or camera -
        # scene.cycles.device is left exactly as saved in the file.
        # The only thing this mode does beyond triggering the render
        # is re-enable whichever GPU hardware is available (see module
        # docstring) so that, if the file itself asks for GPU, it
        # actually gets one instead of a factory-startup-emptied device
        # list.
        # ------------------------------------------------------------
        script = f"""
import bpy
import json

scene = bpy.context.scene

print("[TRZX] Render Mode: Blend File Render Settings - no TRZX overrides "
      "are being applied to engine/device/samples/etc. Rendering with the "
      "settings already saved in this .blend file.")
{_device_restore_block(capability_backend, capability_note)}
{_debug_print_block("BLEND_FILE", blender_exe, blender_version, settings_overridden=False)}
bpy.ops.render.render(animation={settings.render_animation}, write_still={not settings.render_animation})

print("[TRZX] Render complete using the .blend file's own settings.")
"""
        return textwrap.dedent(script).strip() + "\n"

    use_gpu_compute = capability_backend is not None

    script = f"""
import bpy
import json

scene = bpy.context.scene
render = scene.render

print("[TRZX] Render Mode: Global Render Settings - applying TRZX overrides.")

# ---------------- Engine ----------------
scene.render.engine = {settings.engine!r}
{_device_restore_block(capability_backend, capability_note)}
# ---------------- Device choice (per job setting) ----------------
try:
    if {use_gpu_compute}:
        scene.cycles.device = 'GPU'
    else:
        scene.cycles.device = 'CPU'
except Exception as e:
    print(f"[TRZX] Device configuration skipped: {{e}}")

# ---------------- Sampling ----------------
if hasattr(scene, "cycles"):
    scene.cycles.samples = {settings.render_samples}
    scene.cycles.preview_samples = {settings.viewport_samples}
    scene.cycles.use_adaptive_sampling = {settings.use_adaptive_sampling}
    scene.cycles.adaptive_threshold = {settings.noise_threshold}

    # ---------------- Denoising ----------------
    scene.cycles.use_denoising = {settings.use_denoising}
    try:
        scene.cycles.denoiser = {settings.denoiser!r}
    except Exception:
        pass

# ---------------- Resolution ----------------
render.resolution_x = {settings.resolution_x}
render.resolution_y = {settings.resolution_y}
render.resolution_percentage = {settings.resolution_percentage}

# ---------------- Frame range ----------------
scene.frame_start = {settings.frame_start}
scene.frame_end = {settings.frame_end}
scene.frame_step = {settings.frame_step}
render.fps = {settings.fps}

# ---------------- Output ----------------
output_path = {job_output_path!r}
render.filepath = output_path
render.use_overwrite = {settings.overwrite_existing}
render.use_placeholder = {settings.write_placeholder_files}

# ---------------- Output format ----------------
image_settings = render.image_settings
fmt = {settings.output_format!r}
if fmt.startswith("FFMPEG"):
    render.image_settings.file_format = 'FFMPEG'
    container_map = {{"FFMPEG_MP4": "MPEG4", "FFMPEG_MKV": "MKV", "FFMPEG_AVI": "AVI", "FFMPEG_MOV": "QUICKTIME"}}
    render.ffmpeg.format = container_map.get(fmt, "MPEG4")
    render.ffmpeg.codec = 'H264'
else:
    image_settings.file_format = fmt
    try:
        image_settings.color_mode = {settings.color_mode!r}
    except Exception:
        pass
    try:
        image_settings.color_depth = {settings.color_depth!r}
    except Exception:
        pass
    if fmt == "PNG":
        image_settings.compression = {settings.compression}

# ---------------- Color management ----------------
try:
    scene.view_settings.view_transform = {settings.color_management_view_transform!r}
except Exception as e:
    print(f"[TRZX] View transform '{settings.color_management_view_transform}' unavailable: {{e}}")

# ---------------- Render behavior ----------------
render.film_transparent = {settings.transparent_background}
render.use_motion_blur = {settings.use_motion_blur}
scene.render.use_persistent_data = {settings.use_persistent_data}

if hasattr(scene, "cycles") and hasattr(scene.cycles, "tile_size"):
    scene.cycles.tile_size = {settings.tile_size}

scene.render.use_simplify = {settings.simplify_enabled}
if {settings.simplify_enabled}:
    scene.render.simplify_subdivision = {settings.simplify_subdivision}

try:
    scene.view_settings.exposure = {settings.film_exposure}
except Exception:
    pass

print("[TRZX] Render settings applied successfully.")
{_debug_print_block("GLOBAL", blender_exe, blender_version, settings_overridden=True)}
"""
    return textwrap.dedent(script).strip() + "\n"


def write_driver_script(settings: RenderSettings, job_output_path: str, job_id: str,
                         effective_device: Optional[str] = None,
                         blender_exe: str = "", blender_version: str = "Unknown",
                         capability_note: Optional[str] = None) -> str:
    """
    Writes the generated driver script to a temp file and returns its path.
    Caller is responsible for cleanup once the render process exits.
    """
    tmp_dir = os.path.join(tempfile.gettempdir(), "trzx_render_queue")
    os.makedirs(tmp_dir, exist_ok=True)
    script_path = os.path.join(tmp_dir, f"driver_{job_id}.py")
    with open(script_path, "w", encoding="utf-8") as f:
        f.write(build_driver_script(settings, job_output_path, effective_device,
                                     blender_exe, blender_version, capability_note))
    return script_path
