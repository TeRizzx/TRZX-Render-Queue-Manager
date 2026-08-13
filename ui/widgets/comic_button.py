"""
ui/widgets/comic_button.py
----------------------------
ComicPushButton - a QPushButton subclass that hand-paints itself as a
bold, chunky comic-panel control (thick ink outline, irregular angled
silhouette, layered borders, halftone accent, bounce/squash animation)
instead of relying on the default flat-rectangle Qt look.

This widget is purely a *rendering* layer on top of QPushButton:

    * It is a drop-in replacement - same constructor signature, same
      `.clicked` / `.toggled` / `.pressed` / `.released` signals, same
      `setObjectName()`, `setCheckable()`, `setEnabled()`, `setToolTip()`
      etc. Every existing call site keeps working unchanged.
    * It never touches layouts, sizing policy beyond a small comic
      "chunk" padding, or any application/business logic.
    * When the active theme is not the Spider Edition ("comic" style),
      it quietly falls back to the normal QPushButton painting, so
      every other theme is completely unaffected.

Object names recognised for palette/variant selection (all optional -
falls back to a sensible neutral "panel" look otherwise):
    accentButton, outlineButton, toolbarButton, iconButton,
    iconButtonDanger, cardIconButton
"""

from __future__ import annotations

from PySide6.QtCore import (
    Qt, QRectF, QPointF, QPropertyAnimation, QEasingCurve, Property,
    QSequentialAnimationGroup,
)
from PySide6.QtGui import (
    QPainter, QPainterPath, QPen, QColor, QLinearGradient, QFont,
)
from PySide6.QtWidgets import QPushButton, QGraphicsDropShadowEffect, QSizePolicy

from ui.theme_manager import theme_manager

_ICONISH_VARIANTS = {"iconButton", "iconButtonDanger", "cardIconButton", "headerIconButton"}


def _seed_from(*parts) -> float:
    """Deterministic pseudo-random 0..1 float from arbitrary hashables -
    keeps each button's hand-drawn irregularity stable across repaints
    instead of jittering every frame."""
    h = 0
    for p in parts:
        h = (h * 1000003 + hash(p)) & 0xFFFFFFFF
    return (h % 10007) / 10007.0


class ComicPushButton(QPushButton):
    """A QPushButton painted as a bold comic-book panel control."""

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)

        # -- per-instance hand-drawn irregularity (stable, not random-per-frame)
        seed = _seed_from(id(self), text)
        self._tilt_sign = 1.0 if seed < 0.5 else -1.0
        self._corner_seed = seed
        self._cached_size = None
        self._cached_path = None

        # -- animated properties
        self._hover = 0.0
        self._press = 0.0

        self._hover_anim = QPropertyAnimation(self, b"hoverProgress", self)
        self._hover_anim.setDuration(220)
        self._hover_anim.setEasingCurve(QEasingCurve.OutBack)

        self._press_anim = QSequentialAnimationGroup(self)
        _in = QPropertyAnimation(self, b"pressProgress", self)
        _in.setDuration(70)
        _in.setStartValue(0.0)
        _in.setEndValue(1.0)
        _in.setEasingCurve(QEasingCurve.OutQuad)
        _out = QPropertyAnimation(self, b"pressProgress", self)
        _out.setDuration(160)
        _out.setStartValue(1.0)
        _out.setEndValue(0.0)
        _out.setEasingCurve(QEasingCurve.OutCubic)
        self._press_anim.addAnimation(_in)
        self._press_anim.addAnimation(_out)

        # Glow is created lazily (see _update_glow) so we never clobber a
        # glow effect a caller may already have attached via
        # theme_manager.apply_glow() (e.g. the primary "START RENDER"
        # button's existing ambient accent glow) - that pre-existing
        # feature is left completely untouched; ComicPushButton only
        # manages its own hover/press glow on buttons that don't already
        # own one.
        self._glow = None
        self._owns_glow = False

        theme_manager.themeChanged.connect(self._on_theme_changed)

    # -- Qt animated properties -------------------------------------------
    def _get_hover(self):
        return self._hover

    def _set_hover(self, v):
        self._hover = v
        self._update_glow()
        self.update()

    hoverProgress = Property(float, _get_hover, _set_hover)

    def _get_press(self):
        return self._press

    def _set_press(self, v):
        self._press = v
        self._update_glow()
        self.update()

    pressProgress = Property(float, _get_press, _set_press)

    # -- palette / variant helpers -----------------------------------------
    def _is_comic(self) -> bool:
        return theme_manager.get_palette().get("style") == "comic"

    def _variant(self) -> str:
        return self.objectName() or "default"

    def _colors(self):
        p = theme_manager.get_palette()
        variant = self._variant()
        if variant == "accentButton":
            top, bottom = QColor(p["accent_hover"]), QColor(p["accent"])
            ink = QColor("#000000")
            text_color = QColor("#ffffff")
        elif variant == "outlineButton":
            accent2 = p.get("accent2", p["accent"])
            top, bottom = QColor(p["bg_elevated"]), QColor(p["bg_panel"])
            ink = QColor(accent2)
            text_color = QColor(accent2)
        elif variant == "iconButtonDanger":
            top, bottom = QColor(p["bg_elevated"]), QColor(p["bg_panel"])
            ink = QColor(p["error"])
            text_color = QColor(p["text_primary"])
        elif variant in _ICONISH_VARIANTS:
            top, bottom = QColor(p["bg_elevated"]), QColor(p["bg_panel"])
            ink = QColor("#000000")
            text_color = QColor(p["text_secondary"])
        else:  # toolbarButton and generic
            top, bottom = QColor(p["bg_elevated"]), QColor(p["bg_dark"])
            ink = QColor("#000000")
            text_color = QColor(p["text_primary"])
        accent_rgb = p["glow"]
        return top, bottom, ink, text_color, accent_rgb

    def _update_glow(self):
        existing = self.graphicsEffect()
        if existing is not None and not self._owns_glow:
            # Something else (e.g. theme_manager.apply_glow) already owns
            # this widget's glow effect - don't fight it, leave it as-is.
            return
        if not self._is_comic():
            if self._owns_glow and self._glow is not None:
                self._glow.setBlurRadius(0)
            return
        if self._glow is None:
            self._glow = QGraphicsDropShadowEffect(self)
            self._glow.setOffset(0, 0)
            self._glow.setColor(QColor(0, 0, 0, 0))
            self._glow.setBlurRadius(0)
            self.setGraphicsEffect(self._glow)
            self._owns_glow = True
        r, g, b = (int(x) for x in theme_manager.get_palette()["glow"].split(", "))
        strength = int(60 * self._hover + 140 * self._press)
        blur = 10 * self._hover + 14 * self._press
        self._glow.setColor(QColor(r, g, b, min(255, strength)))
        self._glow.setBlurRadius(blur if self.isEnabled() else 0)

    def _on_theme_changed(self, _name):
        self._cached_size = None
        self._update_glow()
        self.update()

    # -- geometry: irregular comic-panel silhouette -------------------------
    def _build_path(self) -> QPainterPath:
        w, h = self.width(), self.height()
        if self._cached_size == (w, h) and self._cached_path is not None:
            return self._cached_path

        margin = 4.0
        rect = QRectF(margin, margin, max(1.0, w - 2 * margin), max(1.0, h - 2 * margin))
        short_side = min(rect.width(), rect.height())
        base_cut = max(4.0, short_side * 0.22)

        def cut(salt):
            j = _seed_from(id(self), salt)
            return base_cut * (0.6 + 0.8 * j)

        def jit(salt, amp=1.6):
            j = _seed_from(id(self), salt) - 0.5
            return j * 2 * amp

        c_tl, c_tr, c_br, c_bl = cut("tl"), cut("tr"), cut("br"), cut("bl")

        x0, y0 = rect.left(), rect.top()
        x1, y1 = rect.right(), rect.bottom()

        pts = [
            QPointF(x0 + c_tl + jit("p1"), y0 + jit("p1b")),
            QPointF(x1 - c_tr + jit("p2"), y0 + jit("p2b")),
            QPointF(x1 + jit("p3"), y0 + c_tr + jit("p3b")),
            QPointF(x1 + jit("p4"), y1 - c_br + jit("p4b")),
            QPointF(x1 - c_br + jit("p5"), y1 + jit("p5b")),
            QPointF(x0 + c_bl + jit("p6"), y1 + jit("p6b")),
            QPointF(x0 + jit("p7"), y1 - c_bl + jit("p7b")),
            QPointF(x0 + jit("p8"), y0 + c_tl + jit("p8b")),
        ]

        path = QPainterPath()
        path.moveTo(pts[0])
        for pt in pts[1:]:
            path.lineTo(pt)
        path.closeSubpath()

        self._cached_size = (w, h)
        self._cached_path = path
        return path

    # -- events ---------------------------------------------------------------
    def enterEvent(self, event):
        if self._is_comic() and self.isEnabled():
            self._hover_anim.stop()
            self._hover_anim.setStartValue(self._hover)
            self._hover_anim.setEndValue(1.0)
            self._hover_anim.start()
        super().enterEvent(event)

    def leaveEvent(self, event):
        if self._is_comic():
            self._hover_anim.stop()
            self._hover_anim.setStartValue(self._hover)
            self._hover_anim.setEndValue(0.0)
            self._hover_anim.setDuration(180)
            self._hover_anim.setEasingCurve(QEasingCurve.OutCubic)
            self._hover_anim.start()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        super().mousePressEvent(event)
        if self._is_comic() and self.isEnabled() and event.button() == Qt.LeftButton:
            self._press_anim.stop()
            self._press_anim.start()

    def resizeEvent(self, event):
        self._cached_size = None
        super().resizeEvent(event)

    def sizeHint(self):
        base = super().sizeHint()
        if not self._is_comic():
            return base
        return type(base)(base.width() + 10, base.height() + 8)

    # -- painting ---------------------------------------------------------------
    def paintEvent(self, event):
        if not self._is_comic():
            super().paintEvent(event)
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)

        top, bottom, ink, text_color, accent_rgb = self._colors()
        path = self._build_path()

        cx, cy = self.width() / 2.0, self.height() / 2.0
        hover_scale = 1.0 + 0.05 * self._hover
        squash_x = hover_scale * (1.0 + 0.05 * self._press)
        squash_y = hover_scale * (1.0 - 0.08 * self._press)
        tilt = self._tilt_sign * 2.2 * self._hover

        painter.save()
        painter.translate(cx, cy)
        painter.rotate(tilt)
        painter.scale(squash_x, squash_y)
        painter.translate(-cx, -cy)

        if not self.isEnabled():
            painter.setOpacity(0.45)

        # 1) ink drop-shadow silhouette (layered border / hand-drawn depth)
        painter.save()
        painter.translate(3, 4)
        painter.fillPath(path, QColor(0, 0, 0, 140))
        painter.restore()

        # 2) bold gradient fill
        grad = QLinearGradient(0, 0, 0, self.height())
        grad.setColorAt(0.0, top)
        grad.setColorAt(1.0, bottom)
        painter.fillPath(path, grad)

        # 3) halftone accent dots (bottom-right corner), comic print texture
        if self.width() >= 56 and self.height() >= 26:
            painter.save()
            painter.setClipPath(path)
            r, g, b = (int(x) for x in accent_rgb.split(", "))
            dot_color = QColor(r, g, b, 60)
            painter.setPen(Qt.NoPen)
            painter.setBrush(dot_color)
            step = 6
            start_x = self.width() * 0.55
            start_y = self.height() * 0.15
            yy = start_y
            row = 0
            while yy < self.height():
                xx = start_x + (step / 2 if row % 2 else 0)
                while xx < self.width():
                    painter.drawEllipse(QPointF(xx, yy), 1.1, 1.1)
                    xx += step
                yy += step
                row += 1
            painter.restore()

        # 4) comic ink highlight (top-left inner stroke, hand-inked look)
        highlight_pen = QPen(QColor(255, 255, 255, 55), 2)
        painter.save()
        painter.setClipPath(path)
        painter.setPen(highlight_pen)
        painter.drawLine(QPointF(6, 5), QPointF(self.width() * 0.6, 5))
        painter.restore()

        # 5) thick black ink outline
        outline_w = 3.0 if self._variant() not in _ICONISH_VARIANTS else 2.4
        pen = QPen(ink, outline_w)
        pen.setJoinStyle(Qt.MiterJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(path)

        # 6) focus ring
        if self.hasFocus():
            focus_pen = QPen(QColor(*(int(x) for x in accent_rgb.split(", ")), 220), 2, Qt.DashLine)
            painter.setPen(focus_pen)
            painter.drawPath(path)

        # 7) text with a tiny comic drop-shadow for pop
        font: QFont = self.font()
        font.setBold(True)
        painter.setFont(font)
        text_rect = self.rect().adjusted(2, 2, -2, -2)
        painter.setPen(QColor(0, 0, 0, 130))
        painter.drawText(text_rect.translated(1, 1), Qt.AlignCenter, self.text())
        painter.setPen(text_color)
        painter.drawText(text_rect, Qt.AlignCenter, self.text())

        painter.restore()
        painter.end()
