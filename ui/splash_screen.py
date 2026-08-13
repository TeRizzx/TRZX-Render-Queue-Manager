"""
ui/splash_screen.py
----------------------
Startup splash screen displaying the TRZX splash artwork (assets/splash.png)
and application name while the main window and background services
(Blender detection, settings load) initialize.

This is a static image splash, not an animated GIF. It's implemented as
a frameless, always-on-top QWidget (not QSplashScreen) so it can host a
custom status message label and a glowing progress bar underneath the
artwork - QSplashScreen's showMessage() alone can't do that layout.

Asset path handling: this module deliberately does NOT compute its own
base-directory / frozen-exe logic. core/app_config.py already does that
once, correctly, for both PyInstaller build modes (--onedir/--onefile),
and every other asset in the app (window icon, tray icon, logo) resolves
through it. Previous versions of this file (and a since-removed
resource_path.py) each had their own separate resolution scheme; those
disagreed with app_config.py's in --onefile builds, which was the actual
cause of the splash/icon not appearing once packaged. Importing
SPLASH_FILE from app_config keeps there being exactly one source of
truth for "where are our assets".
"""

import os

from PySide6.QtCore import Qt, QRect
from PySide6.QtGui import QPainter, QColor, QPen, QPixmap, QFont
from PySide6.QtWidgets import (
    QWidget,
    QLabel,
    QVBoxLayout,
    QGraphicsDropShadowEffect,
    QApplication,
)

from core.app_config import (
    APP_NAME,
    APP_SUBTITLE,
    APP_VERSION,
    SPLASH_FILE,
    COLOR_BG_DARKEST,
    COLOR_ACCENT_RED,
    COLOR_TEXT_PRIMARY,
    COLOR_TEXT_SECONDARY,
)


def _resolve_splash_art() -> str:
    """
    Picks which artwork file the splash should show. Cosmetic-only: if
    the active theme (e.g. Spider Edition) declares a "splash_image"
    override in its palette, use that; otherwise fall back to the
    standard SPLASH_FILE every other theme uses. No timing, message, or
    progress-bar logic here is touched - this only changes which image
    gets loaded further down in _load_art().
    """
    try:
        from ui.theme_manager import theme_manager
        override = theme_manager.get_palette().get("splash_image")
        if override:
            return override
    except Exception:
        pass
    return SPLASH_FILE


class _GlowProgressBar(QWidget):
    """
    Modern rounded progress bar with a soft red glow, driven by
    set_progress(value).
    """

    def __init__(self, parent=None):
        super().__init__(parent)

        self._progress = 0
        self.setFixedHeight(16)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        glow = QGraphicsDropShadowEffect(self)
        glow.setColor(QColor(COLOR_ACCENT_RED))
        glow.setBlurRadius(22)
        glow.setOffset(0, 0)
        self.setGraphicsEffect(glow)

    def set_progress(self, value):
        self._progress = max(0, min(100, value))
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = self.rect().adjusted(1, 1, -1, -1)

        # Track
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(40, 40, 40))
        painter.drawRoundedRect(rect, 7, 7)

        # Fill
        fill_width = int(rect.width() * self._progress / 100)
        if fill_width > 0:
            fill_rect = QRect(rect.left(), rect.top(), fill_width, rect.height())
            painter.setBrush(QColor(COLOR_ACCENT_RED))
            painter.drawRoundedRect(fill_rect, 7, 7)

        # Outline
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(255, 70, 70), 2))
        painter.drawRoundedRect(rect, 7, 7)

        painter.end()


class TRZXSplashScreen(QWidget):
    """
    Borderless, always-on-top splash screen showing assets/splash.png,
    a status message, and a glowing progress bar.

    Exposes the same surface the rest of the app relies on:
      - showMessage(text, alignment=None, color=None)
      - set_progress(value)
      - finish(window)
    so it drops in wherever QSplashScreen (or the old GIF version) was
    previously used, with no changes needed in main.py.
    """

    FIXED_WIDTH = 560
    FIXED_HEIGHT = 360
    ART_HEIGHT = FIXED_HEIGHT - 90

    def __init__(self, image_path: str = SPLASH_FILE, parent=None):
        super().__init__(
            parent,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.SplashScreen,
        )

        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setFixedSize(self.FIXED_WIDTH, self.FIXED_HEIGHT)
        self.setStyleSheet(f"background-color: {COLOR_BG_DARKEST};")

        self._build_ui(image_path)
        self._center_on_screen()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------
    def _build_ui(self, image_path):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # --- splash art area ---------------------------------------------
        self._art_label = QLabel(self)
        self._art_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._art_label.setFixedSize(self.FIXED_WIDTH, self.ART_HEIGHT)
        self._art_label.setStyleSheet("background: transparent;")
        layout.addWidget(self._art_label)

        self._load_art(image_path)

        # --- status message ------------------------------------------------
        self._message_label = QLabel("", self)
        self._message_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._message_label.setStyleSheet(
            f"color: {COLOR_TEXT_PRIMARY}; font-family: 'Segoe UI'; "
            f"font-size: 11pt; background: transparent; padding: 8px 12px 4px 12px;"
        )
        layout.addWidget(self._message_label)

        # --- progress bar ---------------------------------------------------
        bar_wrap = QWidget(self)
        bar_wrap.setStyleSheet("background: transparent;")
        bar_layout = QVBoxLayout(bar_wrap)
        bar_layout.setContentsMargins(30, 4, 30, 18)

        self._progress_bar = _GlowProgressBar(bar_wrap)
        bar_layout.addWidget(self._progress_bar)

        layout.addWidget(bar_wrap)

    def _load_art(self, image_path: str):
        """Loads assets/splash.png, falling back to a generated branded
        placeholder if the asset is missing or fails to decode (e.g. it
        wasn't bundled correctly by PyInstaller)."""
        pixmap = QPixmap(image_path) if image_path and os.path.exists(image_path) else QPixmap()

        if not pixmap.isNull():
            scaled = pixmap.scaled(
                self.FIXED_WIDTH,
                self.ART_HEIGHT,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self._art_label.setPixmap(scaled)
        else:
            self._art_label.setPixmap(self._build_placeholder_pixmap())

    def _build_placeholder_pixmap(self) -> QPixmap:
        """Generates a branded placeholder image if assets/splash.png is missing."""

        pixmap = QPixmap(self.FIXED_WIDTH, self.ART_HEIGHT)
        pixmap.fill(QColor(COLOR_BG_DARKEST))

        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Bottom accent bar
        painter.fillRect(0, self.ART_HEIGHT - 6, self.FIXED_WIDTH, 6, QColor(COLOR_ACCENT_RED))

        # Title
        title_font = QFont("Segoe UI", 22, QFont.Weight.Bold)
        painter.setFont(title_font)
        painter.setPen(QColor(COLOR_TEXT_PRIMARY))
        painter.drawText(
            pixmap.rect().adjusted(0, -20, 0, 0),
            Qt.AlignmentFlag.AlignCenter,
            APP_NAME,
        )

        # Subtitle
        sub_font = QFont("Segoe UI", 10)
        painter.setFont(sub_font)
        painter.setPen(QColor(COLOR_TEXT_SECONDARY))
        painter.drawText(
            pixmap.rect().adjusted(0, 30, 0, 0),
            Qt.AlignmentFlag.AlignCenter,
            APP_SUBTITLE,
        )

        # Version
        painter.setPen(QColor(COLOR_TEXT_SECONDARY))
        painter.drawText(
            pixmap.rect().adjusted(0, 0, -16, -16),
            Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignRight,
            f"v{APP_VERSION}",
        )

        painter.end()

        return pixmap

    def _center_on_screen(self):
        screen = QApplication.primaryScreen()
        if screen is None:
            return

        geo = screen.availableGeometry()
        x = geo.center().x() - self.width() // 2
        y = geo.center().y() - self.height() // 2
        self.move(x, y)

    # ------------------------------------------------------------------
    # Public API (mirrors the subset of QSplashScreen used by main.py)
    # ------------------------------------------------------------------
    def showMessage(self, message, alignment=None, color=None):
        """Kept signature-compatible with QSplashScreen.showMessage so
        existing call sites in main.py don't need to change."""

        self._message_label.setText(message)
        QApplication.processEvents()

    def set_progress(self, value):
        self._progress_bar.set_progress(value)

    def finish(self, window):
        """Closes the splash once the main window is ready."""

        self.close()

        if window is not None:
            window.raise_()
            window.activateWindow()


def create_splash_screen() -> TRZXSplashScreen:
    """Factory kept for API parity with the previous module - callers
    don't need to know about the underlying implementation."""

    return TRZXSplashScreen(_resolve_splash_art())
