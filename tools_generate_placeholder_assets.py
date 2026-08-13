"""
tools_generate_placeholder_assets.py
---------------------------------------
Standalone helper script (NOT part of the running app) that generates
simple placeholder PNG/ICO images into /assets so the application has
something to display before real TRZX branded artwork is dropped in.

Run manually once:
    python tools_generate_placeholder_assets.py

Every image the app references degrades gracefully to a generated
default if missing, per utils/thumbnail_provider.py and ui/splash_screen.py,
so running this script is optional - purely a convenience.
"""

import os
from PIL import Image, ImageDraw, ImageFont

ASSETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
os.makedirs(ASSETS_DIR, exist_ok=True)
os.makedirs(os.path.join(ASSETS_DIR, "dark_theme"), exist_ok=True)
os.makedirs(os.path.join(ASSETS_DIR, "light_theme"), exist_ok=True)

RED = (229, 48, 60, 255)
BLACK = (11, 11, 13, 255)
WHITE = (242, 242, 243, 255)

SIMPLE_ICONS = [
    "cpu", "gpu", "ram", "folder", "render", "settings",
    "play", "pause", "stop", "skip", "retry", "warning", "success", "error",
]


def make_logo(size=256):
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse([8, 8, size - 8, size - 8], fill=BLACK, outline=RED, width=8)
    draw.text((size // 2, size // 2), "TX", fill=WHITE, anchor="mm",
               font=_font(size // 3))
    img.save(os.path.join(ASSETS_DIR, "logo.png"))


def make_splash(w=560, h=320):
    img = Image.new("RGBA", (w, h), BLACK)
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, h - 6, w, h], fill=RED)
    draw.text((w // 2, h // 2 - 20), "TRZX Render Queue Management", fill=WHITE,
               anchor="mm", font=_font(24))
    draw.text((w // 2, h // 2 + 20), "Professional Blender Render Queue Manager", fill=(163, 163, 168, 255),
               anchor="mm", font=_font(12))
    img.save(os.path.join(ASSETS_DIR, "splash.png"))


def make_icon(size=256):
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([8, 8, size - 8, size - 8], radius=32, fill=BLACK, outline=RED, width=10)
    draw.text((size // 2, size // 2), "T", fill=RED, anchor="mm", font=_font(size // 2))
    ico_path = os.path.join(ASSETS_DIR, "icon.ico")
    img.save(ico_path, sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


def make_simple_icon(name, size=64):
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([4, 4, size - 4, size - 4], radius=12, fill=(35, 35, 39, 255), outline=RED, width=3)
    label = name[:2].upper()
    draw.text((size // 2, size // 2), label, fill=WHITE, anchor="mm", font=_font(size // 3))
    img.save(os.path.join(ASSETS_DIR, f"{name}.png"))


def _font(size):
    try:
        return ImageFont.truetype("segoeui.ttf", size)
    except Exception:
        return ImageFont.load_default()


if __name__ == "__main__":
    make_logo()
    make_splash()
    make_icon()
    for name in SIMPLE_ICONS:
        make_simple_icon(name)
    print(f"Placeholder assets written to {ASSETS_DIR}")
