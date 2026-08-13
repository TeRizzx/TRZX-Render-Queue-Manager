"""
ui/theme_manager.py
---------------------
Centralized Theme Manager for TRZX Render Queue Management.

This module is the single source of truth for visual styling: it owns a
registry of color palettes ("themes"), builds the full Qt stylesheet
(QSS) for a given palette, and applies soft neon "glow" effects to key
widgets using QGraphicsDropShadowEffect (QSS alone can't do blurred glow,
so real glow is layered on top of the stylesheet in code).

Adding a new theme is a two-line change: add a palette dict to THEMES.
Nothing else in the application needs to know a new theme exists - the
theme selector in the header/preferences is populated from this registry
automatically.
"""

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QGraphicsDropShadowEffect, QWidget

from core.app_config import ASSETS_DIR, SPIDER_SPLASH_FILE, SPIDER_INTERIOR_FILE
from core.settings_manager import settings

_ASSETS_QSS_PATH = ASSETS_DIR.replace("\\", "/")

# ---------------------------------------------------------------------------
# Palette registry
# ---------------------------------------------------------------------------
# Every palette must define all of these keys. "label" is what's shown in
# the theme selector UI.
THEMES = {
    "crimson": {
        "label": "Crimson",
        "bg_darkest": "#0a0a0c",
        "bg_dark": "#131316",
        "bg_panel": "#19191d",
        "bg_elevated": "#232328",
        "bg_hover": "#2a2a30",
        "border": "#2c2c33",
        "border_soft": "#232328",
        "accent": "#e5303c",
        "accent_hover": "#ff4550",
        "accent_dim": "#5a1418",
        "accent_soft": "#341015",
        "text_primary": "#f3f3f5",
        "text_secondary": "#a3a3ab",
        "text_disabled": "#5c5c64",
        "success": "#3ddc84",
        "warning": "#ffb020",
        "error": "#ff4d4d",
        "glow": "229, 48, 60",
    },
    "sapphire": {
        "label": "Sapphire Blue",
        "bg_darkest": "#0a0c10",
        "bg_dark": "#12151b",
        "bg_panel": "#171a21",
        "bg_elevated": "#20242d",
        "bg_hover": "#272c37",
        "border": "#292f3a",
        "border_soft": "#20242d",
        "accent": "#3b82f6",
        "accent_hover": "#5b98ff",
        "accent_dim": "#173257",
        "accent_soft": "#12223d",
        "text_primary": "#f0f3f8",
        "text_secondary": "#a1abbb",
        "text_disabled": "#5a6273",
        "success": "#3ddc84",
        "warning": "#ffb020",
        "error": "#ff5d5d",
        "glow": "59, 130, 246",
    },
    "violet": {
        "label": "Violet Purple",
        "bg_darkest": "#0c0a10",
        "bg_dark": "#15121b",
        "bg_panel": "#1a1621",
        "bg_elevated": "#241f2c",
        "bg_hover": "#2c2635",
        "border": "#2e2837",
        "border_soft": "#241f2c",
        "accent": "#9147ff",
        "accent_hover": "#a768ff",
        "accent_dim": "#3a1c66",
        "accent_soft": "#28153f",
        "text_primary": "#f3f1f8",
        "text_secondary": "#aca4bb",
        "text_disabled": "#615a72",
        "success": "#3ddc84",
        "warning": "#ffb020",
        "error": "#ff5d78",
        "glow": "145, 71, 255",
    },
    "emerald": {
        "label": "Emerald Green",
        "bg_darkest": "#090c0a",
        "bg_dark": "#111713",
        "bg_panel": "#161d18",
        "bg_elevated": "#1f2822",
        "bg_hover": "#26302a",
        "border": "#28322b",
        "border_soft": "#1f2822",
        "accent": "#22c55e",
        "accent_hover": "#3fdc76",
        "accent_dim": "#134a29",
        "accent_soft": "#0f3320",
        "text_primary": "#f0f5f2",
        "text_secondary": "#a3b3ab",
        "text_disabled": "#5b675f",
        "success": "#3ddc84",
        "warning": "#ffb020",
        "error": "#ff5d5d",
        "glow": "34, 197, 94",
    },
    "carbon": {
        "label": "Carbon Neutral",
        "bg_darkest": "#0a0a0a",
        "bg_dark": "#131313",
        "bg_panel": "#191919",
        "bg_elevated": "#212121",
        "bg_hover": "#292929",
        "border": "#2b2b2b",
        "border_soft": "#212121",
        "accent": "#8a8f98",
        "accent_hover": "#aeb3bb",
        "accent_dim": "#3a3c40",
        "accent_soft": "#26282c",
        "text_primary": "#f0f0f0",
        "text_secondary": "#a4a4a8",
        "text_disabled": "#5c5c60",
        "success": "#3ddc84",
        "warning": "#ffb020",
        "error": "#ff4d4d",
        "glow": "160, 165, 175",
    },
    "pearl": {
        "label": "Pearl Light",
        "bg_darkest": "#eef0f3",
        "bg_dark": "#e6e8ec",
        "bg_panel": "#ffffff",
        "bg_elevated": "#f4f5f7",
        "bg_hover": "#e9ebef",
        "border": "#dcdfe4",
        "border_soft": "#e9ebef",
        "accent": "#d81f2e",
        "accent_hover": "#f0303f",
        "accent_dim": "#f6c7cb",
        "accent_soft": "#fbe6e8",
        "text_primary": "#1a1b1e",
        "text_secondary": "#5b5f68",
        "text_disabled": "#9ea2ab",
        "success": "#1fa25c",
        "warning": "#b8790a",
        "error": "#d3222c",
        "glow": "216, 31, 46",
    },
    "spider": {
        "label": "Spider Edition",
        "bg_darkest": "#08080a",
        "bg_dark": "#111114",
        "bg_panel": "#17171c",
        "bg_elevated": "#212127",
        "bg_hover": "#2a2a32",
        "border": "#33333c",
        "border_soft": "#212127",
        "accent": "#e0212f",
        "accent_hover": "#ff2d3d",
        "accent_dim": "#5c0f16",
        "accent_soft": "#33131a",
        # Comic-only extras (ignored by build_stylesheet unless "style"
        # below is set to "comic") - electric cyan secondary + orange
        # warning, per the Spider Edition brief.
        "accent2": "#00e5ff",
        "accent2_hover": "#4df0ff",
        "accent2_dim": "#0a4a54",
        "accent2_soft": "#0a2a30",
        "text_primary": "#ffffff",
        "text_secondary": "#c7c7d1",
        "text_disabled": "#6b6b75",
        "success": "#3ddc84",
        "warning": "#ff8a1e",
        "error": "#ff4d4d",
        "glow": "224, 33, 47",
        "style": "comic",
        "splash_image": SPIDER_SPLASH_FILE,
        "bg_image": SPIDER_INTERIOR_FILE,
    },
}

DEFAULT_THEME = "crimson"


def _hex_to_rgba(hex_color: str, alpha: float) -> str:
    """'#17171c' + 0.82 -> 'rgba(23, 23, 28, 0.82)' - used to let panels
    stay their normal theme color while letting the interior background
    artwork faintly show through underneath them."""
    hex_color = hex_color.lstrip("#")
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r}, {g}, {b}, {alpha})"


def _legacy_alias(name: str) -> str:
    """Old settings files may still say 'dark' / 'light' - map them forward."""
    return {"dark": "crimson", "light": "pearl"}.get(name, name)


# ---------------------------------------------------------------------------
# Stylesheet builder
# ---------------------------------------------------------------------------
def _comic_overrides(p: dict) -> str:
    """
    Extra QSS appended on top of the base stylesheet when a palette opts
    in with "style": "comic" (currently just Spider Edition). Purely
    additive/cosmetic: chunkier borders, slightly irregular comic-panel
    corners, and the electric-cyan secondary / orange-warning accents
    called for by the theme brief. Every selector here already exists in
    the base sheet above - later rules win in Qt's QSS cascade, so this
    only ever restyles appearance, never adds/removes widgets or wiring.
    """
    accent2 = p.get("accent2", p["accent"])
    accent2_hover = p.get("accent2_hover", p["accent_hover"])
    accent2_soft = p.get("accent2_soft", p["accent_soft"])
    accent2_dim = p.get("accent2_dim", p["accent_dim"])

    return f"""
/* ==================== Spider Edition comic overrides ==================== */
QPushButton {{
    border: 2px solid {p['border']};
    border-radius: 6px 12px 6px 12px;
    font-weight: 700;
}}
QPushButton:hover {{
    border-color: {p['accent']};
}}
QPushButton:pressed {{
    padding-top: 8px;
    padding-bottom: 6px;
}}
QPushButton#accentButton {{
    border: 2px solid #000000;
    border-radius: 4px 14px 4px 14px;
    font-weight: 800;
    letter-spacing: 0.5px;
}}
QPushButton#outlineButton {{
    border: 2px solid {accent2};
    color: {accent2};
    border-radius: 10px 4px 10px 4px;
}}
QPushButton#outlineButton:hover {{
    background-color: {accent2_soft};
    border-color: {accent2_hover};
}}
QPushButton#toolbarButton, QPushButton#cardIconButton {{
    border: 2px solid {p['border']};
    border-radius: 4px 10px 4px 10px;
}}
QPushButton#toolbarButton:hover, QPushButton#cardIconButton:hover {{
    border-color: {accent2};
    color: {accent2};
}}
QPushButton#segmentTab:checked {{
    background-color: {accent2};
    color: #05080a;
    font-weight: 800;
}}
QPushButton#sidebarButton:checked {{
    border-left: 3px solid {accent2};
}}
QFrame#panel, QFrame#jobCard, QFrame#diagJobGroup, QFrame#diagSummaryFooter,
QFrame#sidebarStatusCard {{
    border: 2px solid {p['border']};
    border-radius: 4px 14px 4px 14px;
}}
QFrame#jobCard[active="true"] {{
    border: 2px solid {p['accent']};
}}
QFrame#previewArea {{
    border: 2px solid {accent2_dim};
    border-radius: 4px 14px 4px 14px;
}}
QTabBar::tab:selected {{
    color: {accent2};
    border-bottom: 2px solid {accent2};
}}
QComboBox#themeSelector:hover {{
    border-color: {accent2};
}}

/* -------------------------------------------------------------------
   Interior background artwork visibility.
   _InteriorBackground already paints the Spider Edition artwork behind
   centralWidget at ~50% opacity. QMainWindow/#centralWidget's own solid
   fill above is only redundant coverage over that same painted layer,
   so drop it to transparent; every chrome panel that used to be a
   fully opaque bg color becomes a translucent tint instead, so the
   artwork stays faintly visible underneath the header, sidebar, and
   every card/panel (Queue, Preview, Global Settings, tabs, status bar)
   without changing any layout, sizing, or widget behavior.
   ------------------------------------------------------------------- */
QMainWindow, QWidget#centralWidget {{
    background-color: transparent;
}}
QFrame#headerBar {{
    background-color: {_hex_to_rgba(p['bg_dark'], 0.80)};
}}
QFrame#sidebar {{
    background-color: {_hex_to_rgba(p['bg_dark'], 0.80)};
}}
QFrame#panel, QFrame#jobCard, QFrame#diagJobGroup, QFrame#diagSummaryFooter,
QFrame#sidebarStatusCard {{
    background-color: {_hex_to_rgba(p['bg_panel'], 0.82)};
}}
QFrame#panelHeader {{
    background-color: transparent;
}}
QFrame#previewArea {{
    background-color: {_hex_to_rgba(p['bg_darkest'], 0.78)};
}}
QTabWidget::pane {{
    background-color: {_hex_to_rgba(p['bg_panel'], 0.80)};
}}
QStatusBar {{
    background-color: {_hex_to_rgba(p['bg_dark'], 0.85)};
}}
"""


def build_stylesheet(p: dict) -> str:
    """Builds the full application QSS from a palette dict."""
    base = f"""
* {{
    font-family: 'Segoe UI Variable', 'Segoe UI', 'Inter', sans-serif;
    outline: none;
}}

QMainWindow, QWidget#centralWidget {{
    background-color: {p['bg_darkest']};
}}

QWidget {{
    background-color: transparent;
    color: {p['text_primary']};
    font-size: 13px;
}}

QToolTip {{
    background-color: {p['bg_elevated']};
    color: {p['text_primary']};
    border: 1px solid {p['accent']};
    border-radius: 6px;
    padding: 4px 8px;
}}

/* ==================== Header ==================== */
QFrame#headerBar {{
    background-color: {p['bg_dark']};
    border-bottom: 1px solid {p['border']};
}}
QLabel#appTitle {{
    color: {p['text_primary']};
    font-size: 19px;
    font-weight: 700;
    letter-spacing: 0.3px;
}}
QLabel#appLogoMark {{
    color: {p['accent']};
    font-size: 22px;
    font-weight: 800;
    letter-spacing: 1px;
}}
QLabel#appSubtitle {{
    color: {p['text_secondary']};
    font-size: 10px;
    font-weight: 600;
    letter-spacing: 1.5px;
}}
QLabel#versionTag {{
    color: {p['text_disabled']};
    font-size: 11px;
}}

/* Header info badges (Blender / Device / Engine / Backend) */
QFrame#headerBadge {{
    background-color: transparent;
    border-right: 1px solid {p['border']};
}}
QLabel#badgeIcon {{
    font-size: 18px;
    color: {p['accent']};
}}
QLabel#badgeLabel {{
    color: {p['text_disabled']};
    font-size: 9px;
    font-weight: 700;
    letter-spacing: 1px;
}}
QLabel#badgeValue {{
    color: {p['text_primary']};
    font-size: 12px;
    font-weight: 600;
}}

/* Theme selector pill */
QComboBox#themeSelector {{
    background-color: {p['bg_elevated']};
    border: 1px solid {p['border']};
    border-radius: 8px;
    padding: 5px 10px;
    color: {p['text_primary']};
    font-weight: 600;
    min-width: 110px;
}}
QComboBox#themeSelector:hover {{ border-color: {p['accent']}; }}
QComboBox#themeSelector::drop-down {{ border: none; width: 22px; }}
QComboBox#themeSelector QAbstractItemView {{
    background-color: {p['bg_elevated']};
    border: 1px solid {p['border']};
    selection-background-color: {p['accent_soft']};
    selection-color: {p['text_primary']};
    outline: none;
    padding: 4px;
}}

QPushButton#headerIconButton {{
    background-color: transparent;
    border: 1px solid {p['border']};
    border-radius: 8px;
    padding: 6px 9px;
    font-size: 14px;
    color: {p['text_secondary']};
}}
QPushButton#headerIconButton:hover {{
    border-color: {p['accent']};
    color: {p['accent']};
    background-color: {p['accent_soft']};
}}

/* ==================== Sidebar ==================== */
QFrame#sidebar {{
    background-color: {p['bg_dark']};
    border-right: 1px solid {p['border']};
}}
QPushButton#sidebarButton {{
    background-color: transparent;
    color: {p['text_secondary']};
    text-align: left;
    padding: 10px 14px;
    border: none;
    border-left: 3px solid transparent;
    border-radius: 0px;
    font-weight: 500;
    font-size: 13px;
}}
QPushButton#sidebarButton:hover {{
    background-color: {p['bg_elevated']};
    color: {p['text_primary']};
}}
QPushButton#sidebarButton:checked {{
    background-color: {p['accent_soft']};
    color: {p['text_primary']};
    border-left: 3px solid {p['accent']};
    font-weight: 700;
}}
QLabel#sidebarBadge {{
    background-color: {p['accent']};
    color: #ffffff;
    font-size: 10px;
    font-weight: 700;
    border-radius: 8px;
    padding: 1px 6px;
}}
QFrame#sidebarStatusCard {{
    background-color: {p['bg_panel']};
    border: 1px solid {p['border']};
    border-radius: 12px;
}}
QLabel#sidebarStatusTitle {{
    color: {p['accent']};
    font-size: 11px;
    font-weight: 800;
    letter-spacing: 1px;
}}
QLabel#sidebarStatusPercent {{
    color: {p['text_primary']};
    font-size: 26px;
    font-weight: 800;
}}
QLabel#sidebarStatMeta {{
    color: {p['text_secondary']};
    font-size: 11px;
}}
QLabel#sidebarStatValue {{
    color: {p['text_primary']};
    font-size: 11px;
    font-weight: 600;
}}

/* ==================== Panels / cards ==================== */
QFrame#panel {{
    background-color: {p['bg_panel']};
    border: 1px solid {p['border']};
    border-radius: 12px;
}}
QFrame#panelHeader {{
    background-color: transparent;
    border-bottom: 1px solid {p['border']};
}}
QLabel#panelTitle {{
    color: {p['text_primary']};
    font-size: 13px;
    font-weight: 800;
    letter-spacing: 0.5px;
}}

/* Segmented switch (Global Settings / Render Preview) */
QFrame#segmentedSwitch {{
    background-color: {p['bg_elevated']};
    border: 1px solid {p['border']};
    border-radius: 9px;
}}
QPushButton#segmentTab {{
    background-color: transparent;
    border: none;
    border-radius: 7px;
    color: {p['text_secondary']};
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.3px;
    padding: 7px 12px;
}}
QPushButton#segmentTab:hover {{
    color: {p['text_primary']};
}}
QPushButton#segmentTab:checked {{
    background-color: {p['accent']};
    color: #ffffff;
}}

/* Render Preview panel */
QFrame#previewArea {{
    background-color: {p['bg_darkest']};
    border: 1px solid {p['border']};
    border-radius: 10px;
}}
QLabel#previewImageLabel {{
    background-color: transparent;
}}
QLabel#previewStatusLabel {{
    color: {p['text_secondary']};
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.3px;
}}
QLabel#previewStatusLabel[state="live"] {{
    color: {p['accent']};
}}
QLabel#previewStatusLabel[state="completed"] {{
    color: {p['success']};
}}
QPushButton#clearPreviewBtn {{
    background-color: transparent;
    border: 1px solid {p['border']};
    color: {p['text_secondary']};
    font-size: 11px;
    font-weight: 600;
    padding: 5px 12px;
    border-radius: 7px;
}}
QPushButton#clearPreviewBtn:hover {{
    color: {p['text_primary']};
    border-color: {p['accent_dim']};
}}
QPushButton#clearPreviewBtn:disabled {{
    color: {p['text_disabled']};
    border-color: {p['border_soft']};
}}

QFrame#jobCard {{
    background-color: {p['bg_panel']};
    border: 1px solid {p['border']};
    border-radius: 10px;
}}
QFrame#jobCard[active="true"] {{
    border: 1px solid {p['accent']};
    background-color: {p['accent_soft']};
}}
QFrame#jobCard[selected="true"] {{
    border: 1px solid {p['text_secondary']};
}}
QLabel#jobOrderBadge {{
    background-color: {p['bg_elevated']};
    color: {p['text_secondary']};
    font-weight: 700;
    font-size: 11px;
    border-radius: 8px;
    border: 1px solid {p['border']};
}}
QLabel#jobThumb {{
    background-color: {p['bg_elevated']};
    border: 1px solid {p['border']};
    border-radius: 8px;
}}
QLabel#jobTitle {{
    color: {p['text_primary']};
    font-size: 13px;
    font-weight: 700;
}}
QLabel#jobMeta {{
    color: {p['text_secondary']};
    font-size: 11px;
}}
QLabel#jobPath {{
    color: {p['text_disabled']};
    font-size: 10px;
}}
QLabel#jobTimeLabel {{
    color: {p['text_secondary']};
    font-size: 10px;
}}

/* Status badges */
QLabel#statusBadge {{
    border-radius: 5px;
    padding: 3px 10px;
    font-size: 10px;
    font-weight: 800;
    letter-spacing: 0.5px;
}}
QLabel#statusBadge[status="queued"] {{
    color: {p['text_secondary']};
    background-color: {p['bg_elevated']};
    border: 1px solid {p['border']};
}}
QLabel#statusBadge[status="rendering"] {{
    color: {p['accent']};
    background-color: {p['accent_soft']};
    border: 1px solid {p['accent']};
}}
QLabel#statusBadge[status="paused"] {{
    color: {p['warning']};
    background-color: rgba(255, 176, 32, 0.12);
    border: 1px solid {p['warning']};
}}
QLabel#statusBadge[status="completed"] {{
    color: {p['success']};
    background-color: rgba(61, 220, 132, 0.12);
    border: 1px solid {p['success']};
}}
QLabel#statusBadge[status="failed"] {{
    color: {p['error']};
    background-color: rgba(255, 77, 77, 0.12);
    border: 1px solid {p['error']};
}}
QLabel#statusBadge[status="stopped"] {{
    color: {p['warning']};
    background-color: rgba(255, 176, 32, 0.10);
    border: 1px solid {p['border']};
}}

/* Per-job Queue Diagnostics badge (job card) */
QLabel#diagStatusBadge {{
    border-radius: 5px;
    padding: 3px 8px;
    font-size: 10px;
    font-weight: 800;
}}
QLabel#diagStatusBadge[status="none"] {{
    color: {p['text_disabled']};
    background-color: {p['bg_elevated']};
    border: 1px solid {p['border']};
}}
QLabel#diagStatusBadge[status="pass"] {{
    color: {p['success']};
    background-color: rgba(61, 220, 132, 0.12);
    border: 1px solid {p['success']};
}}
QLabel#diagStatusBadge[status="warn"] {{
    color: {p['warning']};
    background-color: rgba(255, 176, 32, 0.12);
    border: 1px solid {p['warning']};
}}
QLabel#diagStatusBadge[status="fail"] {{
    color: {p['error']};
    background-color: rgba(255, 77, 77, 0.12);
    border: 1px solid {p['error']};
}}

/* Queue Diagnostics results dialog */
QFrame#diagJobGroup {{
    background-color: {p['bg_panel']};
    border: 1px solid {p['border']};
    border-radius: 10px;
}}
QLabel#diagJobBadge {{
    border-radius: 5px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 800;
}}
QLabel#diagJobBadge[status="pass"] {{
    color: {p['success']};
    background-color: rgba(61, 220, 132, 0.12);
    border: 1px solid {p['success']};
}}
QLabel#diagJobBadge[status="warn"] {{
    color: {p['warning']};
    background-color: rgba(255, 176, 32, 0.12);
    border: 1px solid {p['warning']};
}}
QLabel#diagJobBadge[status="fail"] {{
    color: {p['error']};
    background-color: rgba(255, 77, 77, 0.12);
    border: 1px solid {p['error']};
}}
QFrame#diagItemRow {{
    background-color: {p['bg_elevated']};
    border: 1px solid {p['border_soft']};
    border-radius: 8px;
}}
QLabel#diagItemName {{
    color: {p['text_primary']};
    font-size: 12px;
    font-weight: 700;
}}
QLabel#diagItemCategory {{
    color: {p['text_disabled']};
    font-size: 10px;
    font-weight: 600;
    letter-spacing: 0.5px;
}}
QLabel#diagItemIcon[status="pass"] {{ color: {p['success']}; font-weight: 900; }}
QLabel#diagItemIcon[status="warn"] {{ color: {p['warning']}; font-weight: 900; }}
QLabel#diagItemIcon[status="fail"] {{ color: {p['error']}; font-weight: 900; }}
QLabel#diagItemFix {{
    color: {p['text_secondary']};
    font-size: 11px;
    font-style: italic;
}}
QFrame#diagSummaryFooter {{
    background-color: {p['bg_panel']};
    border: 1px solid {p['border']};
    border-radius: 10px;
}}
QLabel#diagOverallStatus {{
    font-size: 15px;
    font-weight: 800;
}}
QLabel#diagOverallStatus[status="pass"] {{ color: {p['success']}; }}
QLabel#diagOverallStatus[status="warn"] {{ color: {p['warning']}; }}
QLabel#diagOverallStatus[status="fail"] {{ color: {p['error']}; }}

QListWidget#jobList {{
    background-color: transparent;
    border: none;
}}
QListWidget#jobList::item {{
    background-color: transparent;
    border: none;
    padding: 0px;
}}
QListWidget#jobList::item:selected {{
    background-color: transparent;
}}

/* ==================== Buttons ==================== */
QPushButton {{
    background-color: {p['bg_elevated']};
    color: {p['text_primary']};
    border: 1px solid {p['border']};
    border-radius: 8px;
    padding: 7px 14px;
}}
QPushButton:hover {{
    background-color: {p['bg_hover']};
    border-color: {p['accent_dim']};
}}
QPushButton:pressed {{
    background-color: {p['accent_dim']};
}}
QPushButton:disabled {{
    color: {p['text_disabled']};
    background-color: {p['bg_panel']};
}}
QPushButton#accentButton {{
    background-color: {p['accent']};
    border: 1px solid {p['accent']};
    font-weight: 700;
    color: #ffffff;
    padding: 8px 18px;
    border-radius: 8px;
}}
QPushButton#accentButton:hover {{
    background-color: {p['accent_hover']};
    border-color: {p['accent_hover']};
}}
QPushButton#accentButton:disabled {{
    background-color: {p['accent_dim']};
    border-color: {p['accent_dim']};
    color: #cccccc;
}}
QPushButton#outlineButton {{
    background-color: transparent;
    border: 1px solid {p['accent_dim']};
    color: {p['accent']};
    font-weight: 600;
}}
QPushButton#outlineButton:hover {{
    background-color: {p['accent_soft']};
    border-color: {p['accent']};
}}
QPushButton#iconButton {{
    background-color: transparent;
    border: 1px solid transparent;
    padding: 6px;
    border-radius: 7px;
    color: {p['text_secondary']};
}}
QPushButton#iconButton:hover {{
    background-color: {p['bg_elevated']};
    border-color: {p['border']};
    color: {p['text_primary']};
}}
QPushButton#iconButtonDanger:hover {{
    background-color: rgba(255, 77, 77, 0.12);
    color: {p['error']};
    border-color: {p['error']};
}}
QPushButton#cardIconButton {{
    background-color: {p['bg_elevated']};
    border: 1px solid {p['border']};
    border-radius: 7px;
    padding: 5px;
    color: {p['text_secondary']};
}}
QPushButton#cardIconButton:hover {{
    color: {p['accent']};
    border-color: {p['accent']};
    background-color: {p['accent_soft']};
}}
QPushButton#toolbarButton {{
    background-color: {p['bg_elevated']};
    border: 1px solid {p['border']};
    border-radius: 8px;
    padding: 7px 12px;
    font-weight: 600;
    font-size: 12px;
}}
QPushButton#toolbarButton:hover {{
    border-color: {p['accent']};
    color: {p['accent']};
}}

/* ==================== Inputs ==================== */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit {{
    background-color: {p['bg_elevated']};
    border: 1px solid {p['border']};
    border-radius: 7px;
    padding: 5px 8px;
    color: {p['text_primary']};
    selection-background-color: {p['accent']};
}}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
    border: 1px solid {p['accent']};
}}
QComboBox::drop-down {{
    border: none;
    width: 22px;
}}
QComboBox QAbstractItemView {{
    background-color: {p['bg_elevated']};
    border: 1px solid {p['border']};
    selection-background-color: {p['accent_soft']};
    selection-color: {p['text_primary']};
    outline: none;
}}
QSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{
    width: 16px;
    background-color: {p['bg_elevated']};
    border-left: 1px solid {p['border']};
}}

QCheckBox {{
    spacing: 8px;
    color: {p['text_primary']};
}}
QCheckBox::indicator {{
    width: 16px; height: 16px;
    border: 1px solid {p['border']};
    border-radius: 4px;
    background: {p['bg_elevated']};
}}
QCheckBox::indicator:checked {{
    background: {p['accent']};
    border-color: {p['accent']};
}}

QSlider::groove:horizontal {{
    height: 4px;
    background: {p['bg_elevated']};
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    background: {p['accent']};
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 7px;
}}
QSlider::sub-page:horizontal {{
    background: {p['accent']};
    border-radius: 2px;
}}

/* ==================== Tables (dialogs still use these) ==================== */
QTableWidget, QTreeWidget {{
    background-color: {p['bg_panel']};
    alternate-background-color: {p['bg_dark']};
    gridline-color: {p['border']};
    border: 1px solid {p['border']};
    border-radius: 8px;
    selection-background-color: {p['accent_soft']};
    selection-color: {p['text_primary']};
}}
QHeaderView::section {{
    background-color: {p['bg_dark']};
    color: {p['text_secondary']};
    padding: 6px;
    border: none;
    border-bottom: 2px solid {p['accent']};
    font-weight: 600;
}}
QTableWidget::item {{
    padding: 4px;
    border-bottom: 1px solid {p['border']};
}}

/* ==================== Progress bars ==================== */
QProgressBar {{
    background-color: {p['bg_elevated']};
    border: 1px solid {p['border']};
    border-radius: 6px;
    text-align: center;
    color: {p['text_primary']};
    height: 14px;
    font-size: 10px;
}}
QProgressBar::chunk {{
    background-color: {p['accent']};
    border-radius: 5px;
}}
QProgressBar#miniStat::chunk {{
    background-color: {p['accent']};
    border-radius: 5px;
}}

/* ==================== Tabs ==================== */
QTabWidget::pane {{
    border: 1px solid {p['border']};
    border-radius: 10px;
    top: -1px;
    background-color: {p['bg_panel']};
}}
QTabBar::tab {{
    background: transparent;
    color: {p['text_secondary']};
    padding: 8px 16px;
    border: none;
    border-bottom: 2px solid transparent;
    font-weight: 700;
    font-size: 11px;
    letter-spacing: 0.5px;
}}
QTabBar::tab:selected {{
    color: {p['accent']};
    border-bottom: 2px solid {p['accent']};
}}
QTabBar::tab:hover:!selected {{
    color: {p['text_primary']};
}}

/* ==================== Status bar ==================== */
QStatusBar {{
    background-color: {p['bg_dark']};
    color: {p['text_secondary']};
    border-top: 1px solid {p['border']};
}}
QStatusBar::item {{ border: none; }}
QLabel#statusChipLabel {{
    color: {p['text_secondary']};
    font-size: 11px;
}}
QLabel#statusChipValue {{
    color: {p['text_primary']};
    font-size: 11px;
    font-weight: 700;
}}
QFrame#statusDivider {{
    background-color: {p['border']};
}}
QLabel#statusDotOk {{
    color: {p['success']};
    font-size: 14px;
}}

/* ==================== Scrollbars ==================== */
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 0;
}}
QScrollBar::handle:vertical {{
    background: {p['bg_elevated']};
    border-radius: 5px;
    min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{
    background: {p['accent_dim']};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 0;
}}
QScrollBar::handle:horizontal {{
    background: {p['bg_elevated']};
    border-radius: 5px;
    min-width: 24px;
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0px; }}

/* ==================== Splitter ==================== */
QSplitter::handle {{
    background-color: {p['border']};
}}
QSplitter::handle:hover {{
    background-color: {p['accent_dim']};
}}

/* ==================== Group boxes ==================== */
QGroupBox {{
    border: 1px solid {p['border']};
    border-radius: 8px;
    margin-top: 12px;
    padding-top: 12px;
    font-weight: 600;
    color: {p['text_secondary']};
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 6px;
    color: {p['accent']};
}}

QMenu {{
    background-color: {p['bg_elevated']};
    border: 1px solid {p['border']};
    border-radius: 8px;
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 22px 6px 12px;
    border-radius: 5px;
    color: {p['text_primary']};
}}
QMenu::item:selected {{
    background-color: {p['accent_soft']};
    color: {p['accent']};
}}
"""
    if p.get("style") == "comic":
        return base + _comic_overrides(p)
    return base


# ---------------------------------------------------------------------------
# ThemeManager
# ---------------------------------------------------------------------------
class ThemeManager(QObject):
    """
    Owns the active theme, persists the selection, builds/applies the
    stylesheet, and layers real glow effects onto widgets that opt in.
    Import the module-level `theme_manager` singleton everywhere.
    """

    themeChanged = Signal(str)

    def __init__(self):
        super().__init__()
        stored = _legacy_alias(settings.get("theme", DEFAULT_THEME))
        self._current = stored if stored in THEMES else DEFAULT_THEME
        self._glow_widgets = []  # [(widget, base_radius)] for live theme updates

    # -- registry -----------------------------------------------------
    def available_themes(self):
        """Returns [(key, label), ...] in a stable, friendly order."""
        order = ["crimson", "sapphire", "violet", "emerald", "carbon", "pearl", "spider"]
        return [(k, THEMES[k]["label"]) for k in order if k in THEMES]

    def get_palette(self, name: str = None) -> dict:
        name = _legacy_alias(name or self._current)
        return THEMES.get(name, THEMES[DEFAULT_THEME])

    @property
    def current(self) -> str:
        return self._current

    def current_label(self) -> str:
        return self.get_palette(self._current)["label"]

    # -- application ----------------------------------------------------
    def stylesheet(self, name: str = None) -> str:
        return build_stylesheet(self.get_palette(name))

    def apply(self, target: QWidget, name: str = None, persist: bool = True):
        """Applies the theme's QSS to `target` (usually QApplication or the
        main window) and refreshes any registered glow effects."""
        name = _legacy_alias(name or self._current)
        if name not in THEMES:
            name = DEFAULT_THEME
        self._current = name
        target.setStyleSheet(self.stylesheet(name))
        if persist:
            settings.set("theme", name)
        self._refresh_glows()
        self.themeChanged.emit(name)

    # -- glow effects -----------------------------------------------------
    def apply_glow(self, widget: QWidget, radius: int = 22, y_offset: int = 0, strength: int = 210):
        """
        Attaches a soft neon glow (QGraphicsDropShadowEffect) in the
        current accent color to `widget`, and remembers it so the glow
        color updates automatically on theme change.
        """
        effect = QGraphicsDropShadowEffect(widget)
        effect.setBlurRadius(radius)
        effect.setOffset(0, y_offset)
        widget.setGraphicsEffect(effect)
        self._glow_widgets.append((widget, effect, strength))
        self._set_glow_color(effect, strength)
        return effect

    def _set_glow_color(self, effect: QGraphicsDropShadowEffect, strength: int):
        r, g, b = (int(x) for x in self.get_palette()["glow"].split(", "))
        effect.setColor(QColor(r, g, b, strength))

    def _refresh_glows(self):
        stale = []
        for widget, effect, strength in self._glow_widgets:
            try:
                self._set_glow_color(effect, strength)
            except RuntimeError:
                stale.append((widget, effect, strength))  # underlying C++ widget was deleted
        for item in stale:
            self._glow_widgets.remove(item)


# Application-wide singleton - import this everywhere.
theme_manager = ThemeManager()
