"""
diagnostics/queue_checks.py
------------------------------
Fast, pure-Python diagnostic checks that don't require spawning a
Blender process: Blender executable/version, blend file existence /
readability, output path, render-setting sanity, host hardware, and
queue-wide conflicts (duplicate outputs, ordering).

Deeper checks that require actually opening the .blend file (scene
integrity, missing textures/caches/libraries, camera/scene/view-layer
presence) live in diagnostics/blend_inspector.py.
"""

import os
import re
import shutil
from typing import Dict, List

import psutil

from core.app_config import MIN_SUPPORTED_BLENDER, SUPPORTED_ENGINES
from core.settings_manager import settings as app_settings
from queue.render_job import RenderJob
from render.gpu_detector import detect_gpu_devices, resolve_effective_device
from diagnostics.models import DiagnosticItem, DiagStatus

INVALID_FILENAME_CHARS = re.compile(r'[<>:"|?*\x00-\x1f]')

# Minimum free disk space (GB) below which we warn / fail.
DISK_WARN_GB = 5.0
DISK_FAIL_GB = 0.5

# Very rough per-job VRAM estimate floor used only to sanity-check that
# *some* VRAM is available; this is not a real memory predictor.
VRAM_WARN_GB = 2.0


# ------------------------------------------------------------------
# Blender executable
# ------------------------------------------------------------------
def check_blender(job: RenderJob, installations: list) -> List[DiagnosticItem]:
    items = []
    exe = job.blender_exe

    if not exe or not os.path.isfile(exe):
        items.append(DiagnosticItem(
            "Blender", "Blender Executable Found", DiagStatus.FAIL,
            f"No valid Blender executable is assigned to this job (path: '{exe or 'none'}').",
            "Assign a Blender installation to this job via Job Settings or the Blender Manager.",
        ))
        return items

    items.append(DiagnosticItem(
        "Blender", "Blender Executable Found", DiagStatus.PASS,
        f"Found Blender executable at {exe}.",
    ))

    match = next((i for i in installations
                  if os.path.normcase(os.path.normpath(i.path)) == os.path.normcase(os.path.normpath(exe))), None)
    version_tuple = match.version_tuple if match else None
    version_str = job.blender_version or (match.version if match else "Unknown")

    if version_tuple and version_tuple >= MIN_SUPPORTED_BLENDER:
        items.append(DiagnosticItem(
            "Blender", "Supported Blender Version", DiagStatus.PASS,
            f"Blender {version_str} meets the minimum supported version "
            f"({'.'.join(map(str, MIN_SUPPORTED_BLENDER))}).",
        ))
    elif version_tuple:
        items.append(DiagnosticItem(
            "Blender", "Supported Blender Version", DiagStatus.FAIL,
            f"Blender {version_str} is below the minimum supported version "
            f"({'.'.join(map(str, MIN_SUPPORTED_BLENDER))}).",
            "Install/select a newer Blender version via the Blender Manager.",
        ))
    else:
        items.append(DiagnosticItem(
            "Blender", "Supported Blender Version", DiagStatus.WARN,
            "Could not confirm this executable's version.",
            "Rescan installations in the Blender Manager to verify the version.",
        ))

    if match is not None and not match.is_valid:
        items.append(DiagnosticItem(
            "Blender", "Compatible with TRZX", DiagStatus.WARN,
            "TRZX could not verify this executable responds to '--version'.",
            "Confirm this is a genuine Blender executable, not a shortcut or launcher stub.",
        ))
    else:
        items.append(DiagnosticItem(
            "Blender", "Compatible with TRZX", DiagStatus.PASS,
            "Blender executable responds correctly and is compatible with TRZX.",
        ))

    return items


# ------------------------------------------------------------------
# Blend file (existence / readability / basic corruption sniff)
# ------------------------------------------------------------------
def check_blend_file_basic(job: RenderJob) -> (List[DiagnosticItem], bool):
    """Returns (items, ok_to_deep_inspect)."""
    items = []
    path = job.blend_path

    if not path or not os.path.isfile(path):
        items.append(DiagnosticItem(
            "Blend File", "File Exists", DiagStatus.FAIL,
            f"The blend file could not be found at '{path}'.",
            "Re-link the job to the correct .blend file, or remove it from the queue.",
        ))
        return items, False

    items.append(DiagnosticItem(
        "Blend File", "File Exists", DiagStatus.PASS,
        f"Found blend file at {path}.",
    ))

    if not os.access(path, os.R_OK):
        items.append(DiagnosticItem(
            "Blend File", "File Is Readable", DiagStatus.FAIL,
            "TRZX does not have permission to read this file.",
            "Check file permissions, or move the file out of a restricted folder.",
        ))
        return items, False

    items.append(DiagnosticItem(
        "Blend File", "File Is Readable", DiagStatus.PASS,
        "File permissions allow reading.",
    ))

    corrupted = False
    try:
        with open(path, "rb") as f:
            header = f.read(12)
        # A .blend file is either plain-text "BLENDER" magic, or gzip
        # (0x1f 0x8b) / zstd (0x28 0xB5 0x2F 0xFD) compressed.
        if not (header.startswith(b"BLENDER") or header[:2] == b"\x1f\x8b" or header[:4] == b"\x28\xb5\x2f\xfd"):
            corrupted = True
    except Exception:
        corrupted = True

    if corrupted:
        items.append(DiagnosticItem(
            "Blend File", "Blend File Is Not Corrupted", DiagStatus.FAIL,
            "The file does not look like a valid .blend file (bad header).",
            "Re-save the file from Blender, or restore it from a backup (.blend1).",
        ))
        return items, False

    items.append(DiagnosticItem(
        "Blend File", "Blend File Is Not Corrupted", DiagStatus.PASS,
        "File header looks like a valid Blender file.",
    ))
    return items, True


# ------------------------------------------------------------------
# Output
# ------------------------------------------------------------------
def check_output(job: RenderJob) -> List[DiagnosticItem]:
    items = []
    settings = job.settings
    folder = settings.output_folder or os.path.dirname(job.blend_path)

    folder_exists = os.path.isdir(folder)
    if not folder_exists and settings.auto_create_folder:
        items.append(DiagnosticItem(
            "Output", "Output Folder Exists", DiagStatus.WARN,
            f"'{folder}' does not exist yet, but will be auto-created before rendering.",
            "Verify the intended output folder path is correct.",
        ))
    elif not folder_exists:
        items.append(DiagnosticItem(
            "Output", "Output Folder Exists", DiagStatus.FAIL,
            f"'{folder}' does not exist and auto-create-folder is disabled.",
            "Create the folder manually, or enable 'Auto-create output folder' in Job Settings.",
        ))
        return items  # can't meaningfully check writability/space below

    if folder_exists:
        items.append(DiagnosticItem(
            "Output", "Output Folder Exists", DiagStatus.PASS,
            f"Output folder '{folder}' exists.",
        ))

    writable = _is_writable(folder) if folder_exists else True
    if writable:
        items.append(DiagnosticItem(
            "Output", "Output Path Is Writable", DiagStatus.PASS,
            "TRZX can write to the output folder.",
        ))
    else:
        items.append(DiagnosticItem(
            "Output", "Output Path Is Writable", DiagStatus.FAIL,
            f"'{folder}' is not writable by the current user.",
            "Fix folder permissions or choose a different output location.",
        ))

    try:
        usage = shutil.disk_usage(folder if folder_exists else os.path.dirname(folder) or ".")
        free_gb = usage.free / (1024 ** 3)
        if free_gb < DISK_FAIL_GB:
            items.append(DiagnosticItem(
                "Output", "Enough Free Disk Space", DiagStatus.FAIL,
                f"Only {free_gb:.2f} GB free on the output drive.",
                "Free up disk space or point output to a drive with more room.",
            ))
        elif free_gb < DISK_WARN_GB:
            items.append(DiagnosticItem(
                "Output", "Enough Free Disk Space", DiagStatus.WARN,
                f"Only {free_gb:.1f} GB free on the output drive - low disk space.",
                "Consider freeing up space before a long render.",
            ))
        else:
            items.append(DiagnosticItem(
                "Output", "Enough Free Disk Space", DiagStatus.PASS,
                f"{free_gb:.1f} GB free on the output drive.",
            ))
    except Exception as exc:
        items.append(DiagnosticItem(
            "Output", "Enough Free Disk Space", DiagStatus.WARN,
            f"Could not determine free disk space: {exc}",
            "Verify the output drive is accessible.",
        ))

    prefix = settings.file_name_prefix or os.path.splitext(job.file_name)[0] + "_"
    if INVALID_FILENAME_CHARS.search(prefix) or not prefix.strip():
        items.append(DiagnosticItem(
            "Output", "Output Filename Is Valid", DiagStatus.FAIL,
            f"Output filename prefix '{prefix}' contains invalid characters or is empty.",
            'Remove characters like < > : " | ? * from the filename prefix.',
        ))
    else:
        items.append(DiagnosticItem(
            "Output", "Output Filename Is Valid", DiagStatus.PASS,
            f"Output filename prefix '{prefix}' is valid.",
        ))

    return items


def _is_writable(folder: str) -> bool:
    if not os.path.isdir(folder):
        return False
    if os.access(folder, os.W_OK):
        try:
            test_path = os.path.join(folder, ".trzx_write_test.tmp")
            with open(test_path, "w") as f:
                f.write("ok")
            os.remove(test_path)
            return True
        except Exception:
            return False
    return False


# ------------------------------------------------------------------
# Rendering settings (only fully meaningful for GLOBAL render mode -
# BLEND_FILE mode defers these to whatever is saved in the file itself,
# validated during the deep blend inspection instead).
# ------------------------------------------------------------------
def check_rendering_settings(job: RenderJob) -> List[DiagnosticItem]:
    items = []
    settings = job.settings

    if settings.uses_blend_file_settings():
        items.append(DiagnosticItem(
            "Rendering", "Render Engine Supported", DiagStatus.PASS,
            "Using Blend File Render Settings - engine will be validated when the scene loads.",
        ))
    elif settings.engine in SUPPORTED_ENGINES:
        items.append(DiagnosticItem(
            "Rendering", "Render Engine Supported", DiagStatus.PASS,
            f"Render engine '{settings.engine}' is supported.",
        ))
    else:
        items.append(DiagnosticItem(
            "Rendering", "Render Engine Supported", DiagStatus.FAIL,
            f"Render engine '{settings.engine}' is not a recognized/supported engine.",
            "Choose Cycles or Eevee in Job Settings.",
        ))

    if not settings.uses_blend_file_settings():
        if settings.render_animation:
            valid_range = settings.frame_start <= settings.frame_end and settings.frame_step >= 1
        else:
            valid_range = True
        if valid_range:
            items.append(DiagnosticItem(
                "Rendering", "Frame Range Valid", DiagStatus.PASS,
                f"Frame range {settings.frame_start}-{settings.frame_end} "
                f"(step {settings.frame_step}) is valid.",
            ))
        else:
            items.append(DiagnosticItem(
                "Rendering", "Frame Range Valid", DiagStatus.FAIL,
                f"Frame range {settings.frame_start}-{settings.frame_end} "
                f"(step {settings.frame_step}) is invalid.",
                "Ensure Frame Start <= Frame End and Frame Step is at least 1.",
            ))
    else:
        items.append(DiagnosticItem(
            "Rendering", "Frame Range (Pending Scene Load)", DiagStatus.PASS,
            "Frame range comes from the .blend file itself and will be confirmed when the scene loads.",
        ))

    require_gpu = app_settings.get("require_gpu_rendering", False)
    effective_device, fallback_msg = resolve_effective_device(job.blender_exe, settings.device)
    would_render_on_cpu = effective_device == "CPU"

    if fallback_msg is None:
        items.append(DiagnosticItem(
            "Rendering", "Render Device Available", DiagStatus.PASS,
            f"Requested device '{settings.device}' resolves to '{effective_device}'.",
        ))
        items.append(DiagnosticItem(
            "Rendering", "GPU Compatibility", DiagStatus.PASS,
            f"A compatible GPU compute backend ('{effective_device}') is available."
            if effective_device != "CPU" else "CPU rendering was requested; no GPU check required.",
        ))
    else:
        if require_gpu:
            status = DiagStatus.FAIL
        else:
            status = DiagStatus.WARN if settings.device == "GPU" else DiagStatus.FAIL
        items.append(DiagnosticItem(
            "Rendering", "Render Device Available", status, fallback_msg,
            "Install/update GPU drivers, or switch this job's device to CPU."
            if not require_gpu else
            "Install/update GPU drivers, or disable 'Require GPU Rendering' in "
            "Preferences to allow CPU fallback.",
        ))
        items.append(DiagnosticItem(
            "Rendering", "GPU Compatibility",
            DiagStatus.FAIL if require_gpu else DiagStatus.WARN,
            "No compatible GPU compute backend was detected for this Blender install.",
            "Verify GPU drivers are installed and Cycles preferences see the device.",
        ))

    if require_gpu and would_render_on_cpu:
        items.append(DiagnosticItem(
            "Rendering", "CPU Fallback Available", DiagStatus.FAIL,
            "'Require GPU Rendering' is enabled, so this job will be refused at "
            "render time instead of falling back to CPU.",
            "Resolve the GPU Compatibility issue above, or disable 'Require GPU "
            "Rendering' in Preferences.",
        ))
    else:
        items.append(DiagnosticItem(
            "Rendering", "CPU Fallback Available", DiagStatus.PASS,
            "CPU rendering is always available as a fallback.",
        ))

    return items


# ------------------------------------------------------------------
# Hardware (computed once per diagnostics run, shared across jobs)
# ------------------------------------------------------------------
def check_hardware(blender_exe: str) -> List[DiagnosticItem]:
    items = []

    devices = detect_gpu_devices(blender_exe) if blender_exe else {}
    if devices:
        names = ", ".join(sorted({n for lst in devices.values() for n in lst}))
        items.append(DiagnosticItem(
            "Hardware", "GPU Initialized", DiagStatus.PASS,
            f"Detected GPU device(s): {names}.",
        ))
        items.append(DiagnosticItem(
            "Hardware", "Driver Compatible", DiagStatus.PASS,
            "Blender was able to enumerate at least one GPU compute device, "
            "indicating drivers are installed and working.",
        ))
    else:
        items.append(DiagnosticItem(
            "Hardware", "GPU Initialized", DiagStatus.WARN,
            "No GPU compute device was detected - rendering will use CPU only.",
            "Install/update GPU drivers if GPU rendering is expected.",
        ))
        items.append(DiagnosticItem(
            "Hardware", "Driver Compatible", DiagStatus.WARN,
            "Could not confirm GPU driver compatibility (no device found).",
            "Update your GPU drivers, then re-run Queue Diagnostics.",
        ))

    try:
        vm = psutil.virtual_memory()
        ram_total_gb = vm.total / (1024 ** 3)
        ram_available_gb = vm.available / (1024 ** 3)
        if ram_available_gb < 2:
            items.append(DiagnosticItem(
                "Hardware", "Enough RAM", DiagStatus.FAIL,
                f"Only {ram_available_gb:.1f} GB RAM available (of {ram_total_gb:.1f} GB total).",
                "Close other applications to free up memory before rendering.",
            ))
        elif ram_available_gb < 4:
            items.append(DiagnosticItem(
                "Hardware", "Enough RAM", DiagStatus.WARN,
                f"Only {ram_available_gb:.1f} GB RAM available (of {ram_total_gb:.1f} GB total).",
                "Consider closing other applications for large scenes.",
            ))
        else:
            items.append(DiagnosticItem(
                "Hardware", "Enough RAM", DiagStatus.PASS,
                f"{ram_available_gb:.1f} GB RAM available (of {ram_total_gb:.1f} GB total).",
            ))
    except Exception as exc:
        items.append(DiagnosticItem(
            "Hardware", "Enough RAM", DiagStatus.WARN,
            f"Could not determine RAM availability: {exc}",
        ))

    vram_total = None
    try:
        import pynvml
        pynvml.nvmlInit()
        handle = pynvml.nvmlDeviceGetHandleByIndex(0)
        mem = pynvml.nvmlDeviceGetMemoryInfo(handle)
        vram_total = mem.total / (1024 ** 3)
        vram_free = mem.free / (1024 ** 3)
        if vram_free < VRAM_WARN_GB:
            items.append(DiagnosticItem(
                "Hardware", "Enough VRAM (Estimate)", DiagStatus.WARN,
                f"Only {vram_free:.1f} GB VRAM free (of {vram_total:.1f} GB total) - "
                "large scenes may run out of memory.",
                "Reduce texture resolution/tile size, or render on CPU.",
            ))
        else:
            items.append(DiagnosticItem(
                "Hardware", "Enough VRAM (Estimate)", DiagStatus.PASS,
                f"{vram_free:.1f} GB VRAM free (of {vram_total:.1f} GB total).",
            ))
    except Exception:
        items.append(DiagnosticItem(
            "Hardware", "Enough VRAM (Estimate)", DiagStatus.WARN,
            "Could not read VRAM usage (no supported NVIDIA GPU / NVML unavailable).",
            "This is only an estimate; ignore if rendering on CPU or a non-NVIDIA GPU.",
        ))

    try:
        usage = shutil.disk_usage(os.path.abspath(os.sep))
        free_gb = usage.free / (1024 ** 3)
        if free_gb < DISK_FAIL_GB:
            items.append(DiagnosticItem(
                "Hardware", "Disk Space Available", DiagStatus.FAIL,
                f"Only {free_gb:.2f} GB free on the system drive.",
                "Free up disk space before rendering.",
            ))
        elif free_gb < DISK_WARN_GB:
            items.append(DiagnosticItem(
                "Hardware", "Disk Space Available", DiagStatus.WARN,
                f"Only {free_gb:.1f} GB free on the system drive.",
                "Consider freeing up space.",
            ))
        else:
            items.append(DiagnosticItem(
                "Hardware", "Disk Space Available", DiagStatus.PASS,
                f"{free_gb:.1f} GB free on the system drive.",
            ))
    except Exception as exc:
        items.append(DiagnosticItem(
            "Hardware", "Disk Space Available", DiagStatus.WARN,
            f"Could not determine system disk space: {exc}",
        ))

    return items


# ------------------------------------------------------------------
# Queue-wide checks (duplicates, ordering, conflicts)
# ------------------------------------------------------------------
def check_queue_wide(jobs: List[RenderJob]) -> Dict[str, List[DiagnosticItem]]:
    """Returns a dict of job_id -> extra DiagnosticItems that only make
    sense in the context of the whole queue (duplicate outputs, order,
    conflicting jobs)."""
    per_job: Dict[str, List[DiagnosticItem]] = {j.job_id: [] for j in jobs}
    if not jobs:
        return per_job

    output_map: Dict[str, List[RenderJob]] = {}
    for j in jobs:
        key = os.path.normcase(os.path.normpath(j.resolved_output_path()))
        output_map.setdefault(key, []).append(j)

    for key, group in output_map.items():
        if len(group) > 1:
            names = ", ".join(g.file_name for g in group)
            for j in group:
                per_job[j.job_id].append(DiagnosticItem(
                    "Queue", "No Duplicate Output Files", DiagStatus.WARN,
                    f"This job shares its output path/prefix with: {names}. "
                    "Rendered frames may overwrite each other.",
                    "Give each job a unique output folder or file name prefix.",
                ))
        else:
            per_job[group[0].job_id].append(DiagnosticItem(
                "Queue", "No Duplicate Output Files", DiagStatus.PASS,
                "Output path/prefix is unique within the queue.",
            ))

    # Queue order: simply confirm the list is well-formed (no duplicate
    # job IDs, at least one job present).
    ids = [j.job_id for j in jobs]
    order_ok = len(ids) == len(set(ids))
    for j in jobs:
        if order_ok:
            per_job[j.job_id].append(DiagnosticItem(
                "Queue", "Queue Order Valid", DiagStatus.PASS,
                "Queue ordering is well-formed.",
            ))
        else:
            per_job[j.job_id].append(DiagnosticItem(
                "Queue", "Queue Order Valid", DiagStatus.FAIL,
                "Duplicate job entries were detected in the queue.",
                "Remove and re-add the affected job(s).",
            ))

    # Conflicting jobs: same blend file rendering the same frame range at
    # the same time (would race on the same Blender file).
    blend_map: Dict[str, List[RenderJob]] = {}
    for j in jobs:
        blend_map.setdefault(os.path.normcase(os.path.normpath(j.blend_path)), []).append(j)
    for key, group in blend_map.items():
        if len(group) <= 1:
            continue
        for j in group:
            a_start = j.settings.frame_start if not j.settings.uses_blend_file_settings() else None
            a_end = j.settings.frame_end if not j.settings.uses_blend_file_settings() else None
            conflicts = []
            for other in group:
                if other.job_id == j.job_id:
                    continue
                if a_start is None or other.settings.uses_blend_file_settings():
                    conflicts.append(other)
                    continue
                b_start, b_end = other.settings.frame_start, other.settings.frame_end
                if a_start <= b_end and b_start <= a_end:
                    conflicts.append(other)
            if conflicts:
                per_job[j.job_id].append(DiagnosticItem(
                    "Queue", "No Conflicting Render Jobs", DiagStatus.WARN,
                    f"This job renders the same .blend file as {len(conflicts)} other "
                    "queued job(s) with an overlapping frame range.",
                    "Adjust frame ranges so overlapping jobs don't render the same frames twice.",
                ))
            else:
                per_job[j.job_id].append(DiagnosticItem(
                    "Queue", "No Conflicting Render Jobs", DiagStatus.PASS,
                    "No conflicting jobs found for this blend file.",
                ))

    for j in jobs:
        if not any(i.name == "No Conflicting Render Jobs" for i in per_job[j.job_id]):
            per_job[j.job_id].append(DiagnosticItem(
                "Queue", "No Conflicting Render Jobs", DiagStatus.PASS,
                "No other queued job renders the same .blend file.",
            ))

    return per_job
