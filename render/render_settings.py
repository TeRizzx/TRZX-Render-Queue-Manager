"""
render/render_settings.py
---------------------------
Data model describing every configurable render setting for a single
queued .blend job. This is intentionally a plain dataclass (no Qt
dependency) so it can be unit tested, JSON-serialized for the queue
autosave file, and translated into a generated Python driver script
that gets executed inside Blender via `--python`.
"""

from dataclasses import dataclass, asdict, field
from typing import Optional


@dataclass
class RenderSettings:
    # ---------------- Engine / Device ----------------
    engine: str = "CYCLES"                 # CYCLES | BLENDER_EEVEE_NEXT | BLENDER_EEVEE
    device: str = "GPU"                    # CPU | GPU | CUDA | OPTIX | HIP | ONEAPI | METAL

    # ---------------- Sampling (Cycles) ----------------
    render_samples: int = 128
    viewport_samples: int = 32
    use_adaptive_sampling: bool = True
    noise_threshold: float = 0.01

    # ---------------- Denoising ----------------
    use_denoising: bool = True
    denoiser: str = "OPENIMAGEDENOISE"     # OPENIMAGEDENOISE | OPTIX | NONE

    # ---------------- Resolution ----------------
    resolution_x: int = 1920
    resolution_y: int = 1080
    resolution_percentage: int = 100

    # ---------------- Frame range ----------------
    frame_start: int = 1
    frame_end: int = 250
    frame_step: int = 1
    fps: int = 24

    # ---------------- Output ----------------
    output_folder: str = ""
    auto_create_folder: bool = True
    file_name_prefix: str = ""
    overwrite_existing: bool = True
    write_placeholder_files: bool = True

    # ---------------- Output format ----------------
    output_format: str = "PNG"             # see app_config.IMAGE_FORMATS / VIDEO_FORMATS
    color_mode: str = "RGBA"               # RGB | RGBA
    color_depth: str = "8"                 # 8 | 16 | 32
    compression: int = 15                  # PNG compression 0-100 / EXR codec index depending on fmt
    color_management_view_transform: str = "AgX"

    # ---------------- Render behavior ----------------
    transparent_background: bool = False
    use_motion_blur: bool = False
    use_persistent_data: bool = True
    simplify_enabled: bool = False
    simplify_subdivision: int = 2
    film_exposure: float = 1.0
    tile_size: int = 2048
    use_memory_cache: bool = True

    # ---------------- Job scoped meta ----------------
    render_animation: bool = True          # False = single frame (frame_start only)

    # ---------------- Render Mode Selection ----------------
    # "GLOBAL": TRZX overrides the .blend file's render settings with the
    #           fields above (current/default behavior).
    # "BLEND_FILE": TRZX applies none of the fields above - Blender renders
    #           using exactly what's already saved inside the .blend file,
    #           as if the user pressed Render Animation / Render Image
    #           themselves.
    render_mode: str = "GLOBAL"

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "RenderSettings":
        valid_keys = RenderSettings.__dataclass_fields__.keys()
        filtered = {k: v for k, v in d.items() if k in valid_keys}
        return RenderSettings(**filtered)

    def is_video_format(self) -> bool:
        return self.output_format.startswith("FFMPEG")

    def uses_blend_file_settings(self) -> bool:
        return self.render_mode == "BLEND_FILE"

    def clone(self) -> "RenderSettings":
        return RenderSettings.from_dict(self.to_dict())
