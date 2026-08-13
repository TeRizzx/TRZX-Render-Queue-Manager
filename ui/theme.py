"""
ui/theme.py
------------
Backward-compatible shim over ui.theme_manager. Kept so any code that
still does `from ui.theme import get_stylesheet` keeps working; the real
palette registry and QSS builder now live in ui/theme_manager.py.
"""

from ui.theme_manager import theme_manager, THEMES, build_stylesheet


def get_stylesheet(theme: str = "crimson") -> str:
    return theme_manager.stylesheet(theme)
