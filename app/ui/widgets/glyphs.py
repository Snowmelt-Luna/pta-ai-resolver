"""Crisp, theme-aware line icons painted directly with ``QPainter``.

Every glyph lives in a 24x24 design box and is scaled into the target rect, so
icons stay sharp at any DPI and follow the active light/dark palette.  They are
shared by empty states, the unified message box, toasts and the onboarding tour.
"""

from __future__ import annotations

import math

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QWidget

from app.ui.theme.tokens import palette


def tone_colors(tone: str) -> tuple[str, str]:
    """(foreground, soft background) pair for a semantic tone key."""
    pal = palette()
    mapping = {
        "accent": (pal.accent, pal.accent_soft),
        "success": (pal.success, pal.success_soft),
        "warning": (pal.warning, pal.warning_soft),
        "danger": (pal.danger, pal.danger_soft),
        "info": (pal.info, pal.info_soft),
        "neutral": (pal.text_secondary, pal.surface_alt),
        "tertiary": (pal.text_tertiary, pal.surface_alt),
    }
    return mapping.get(tone, mapping["neutral"])


def resolve_color(value: str | None, default: str = "text_secondary") -> str:
    """Accept an explicit colour (``#rrggbb``) or a palette attribute name."""
    pal = palette()
    if not value:
        return getattr(pal, default, pal.text_secondary)
    if value.startswith("#"):
        return value
    return getattr(pal, value, pal.text_secondary)


def _polyline(painter: QPainter, points: list[tuple[float, float]]) -> None:
    path = QPainterPath()
    path.moveTo(*points[0])
    for x, y in points[1:]:
        path.lineTo(x, y)
    painter.drawPath(path)


def _circle(painter: QPainter, cx: float, cy: float, r: float) -> None:
    painter.drawEllipse(QPointF(cx, cy), r, r)


def _star_points(cx: float, cy: float, outer: float, inner: float) -> list[QPointF]:
    points: list[QPointF] = []
    for index in range(10):
        radius = outer if index % 2 == 0 else inner
        angle = -math.pi / 2 + index * math.pi / 5
        points.append(QPointF(cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
    return points


def paint_glyph(painter: QPainter, name: str, rect: QRectF, color: QColor, stroke: float | None = None) -> None:
    """Draw glyph ``name`` centered inside ``rect`` using ``color``."""
    side = min(rect.width(), rect.height())
    if side <= 0:
        return
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.translate(rect.center().x() - side / 2.0, rect.center().y() - side / 2.0)
    painter.scale(side / 24.0, side / 24.0)
    width = stroke if stroke is not None else 1.7
    pen = QPen(color, width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    if name == "sync":
        _polyline(painter, [(8.0, 20.0), (8.0, 5.0)])
        _polyline(painter, [(4.6, 8.4), (8.0, 5.0), (11.4, 8.4)])
        _polyline(painter, [(16.0, 4.0), (16.0, 19.0)])
        _polyline(painter, [(12.6, 15.6), (16.0, 19.0), (19.4, 15.6)])
    elif name == "search":
        _circle(painter, 10.5, 10.5, 6.2)
        _polyline(painter, [(15.2, 15.2), (20.0, 20.0)])
    elif name == "inbox":
        _polyline(painter, [
            (3.5, 13.2), (6.4, 5.6), (17.6, 5.6), (20.5, 13.2), (20.5, 18.4),
            (19.0, 20.0), (5.0, 20.0), (3.5, 18.4), (3.5, 13.2),
        ])
        _polyline(painter, [(3.5, 13.2), (8.6, 13.2), (10.1, 15.6), (13.9, 15.6), (15.4, 13.2), (20.5, 13.2)])
    elif name == "layers":
        _polyline(painter, [(12.0, 3.4), (20.6, 8.0), (12.0, 12.6), (3.4, 8.0), (12.0, 3.4)])
        _polyline(painter, [(4.2, 12.0), (12.0, 16.2), (19.8, 12.0)])
        _polyline(painter, [(4.2, 16.0), (12.0, 20.2), (19.8, 16.0)])
    elif name == "spark":
        path = QPainterPath()
        path.moveTo(11.0, 3.2)
        path.cubicTo(11.6, 7.6, 14.6, 10.6, 19.0, 11.2)
        path.cubicTo(14.6, 11.8, 11.6, 14.8, 11.0, 19.2)
        path.cubicTo(10.4, 14.8, 7.4, 11.8, 3.0, 11.2)
        path.cubicTo(7.4, 10.6, 10.4, 7.6, 11.0, 3.2)
        painter.drawPath(path)
        _polyline(painter, [(18.8, 3.4), (18.8, 6.6)])
        _polyline(painter, [(17.2, 5.0), (20.4, 5.0)])
    elif name == "bolt":
        _polyline(painter, [(13.2, 2.6), (5.4, 13.4), (11.0, 13.4), (10.4, 21.4), (18.8, 10.2), (13.0, 10.2), (13.2, 2.6)])
    elif name == "key":
        _circle(painter, 8.0, 12.0, 4.2)
        _polyline(painter, [(12.2, 12.0), (21.0, 12.0)])
        _polyline(painter, [(17.4, 12.0), (17.4, 15.6)])
        _polyline(painter, [(20.6, 12.0), (20.6, 15.0)])
    elif name == "user":
        _circle(painter, 12.0, 8.4, 3.8)
        path = QPainterPath()
        path.moveTo(4.4, 20.2)
        path.cubicTo(4.4, 16.0, 7.8, 13.8, 12.0, 13.8)
        path.cubicTo(16.2, 13.8, 19.6, 16.0, 19.6, 20.2)
        painter.drawPath(path)
    elif name == "check":
        _circle(painter, 12.0, 12.0, 8.6)
        _polyline(painter, [(8.0, 12.4), (11.0, 15.4), (16.2, 9.2)])
    elif name == "alert":
        _polyline(painter, [(12.0, 3.8), (21.0, 19.6), (3.0, 19.6), (12.0, 3.8)])
        _polyline(painter, [(12.0, 9.4), (12.0, 14.2)])
        _polyline(painter, [(12.0, 16.9), (12.0, 17.0)])
    elif name == "error":
        _circle(painter, 12.0, 12.0, 8.6)
        _polyline(painter, [(8.9, 8.9), (15.1, 15.1)])
        _polyline(painter, [(15.1, 8.9), (8.9, 15.1)])
    elif name == "info":
        _circle(painter, 12.0, 12.0, 8.6)
        _polyline(painter, [(12.0, 11.2), (12.0, 16.6)])
        _polyline(painter, [(12.0, 7.9), (12.0, 8.0)])
    elif name == "question":
        _circle(painter, 12.0, 12.0, 8.6)
        path = QPainterPath()
        path.moveTo(9.2, 9.5)
        path.cubicTo(9.2, 7.5, 10.6, 6.5, 12.2, 6.5)
        path.cubicTo(13.9, 6.5, 15.1, 7.6, 15.1, 9.2)
        path.cubicTo(15.1, 11.8, 12.0, 12.0, 12.0, 14.6)
        painter.drawPath(path)
        _polyline(painter, [(12.0, 17.5), (12.0, 17.6)])
    elif name == "terminal":
        painter.drawRoundedRect(QRectF(3.4, 5.0, 17.2, 14.0), 2.4, 2.4)
        _polyline(painter, [(7.4, 9.4), (10.4, 12.0), (7.4, 14.6)])
        _polyline(painter, [(12.4, 14.8), (16.4, 14.8)])
    elif name == "star":
        painter.setBrush(color)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawPolygon(_star_points(12.0, 12.4, 9.0, 4.0))
    elif name == "history":
        _circle(painter, 12.0, 12.0, 8.6)
        _polyline(painter, [(12.0, 7.4), (12.0, 12.0), (15.4, 14.0)])
    elif name == "list":
        for y in (7.0, 12.0, 17.0):
            _circle(painter, 5.2, y, 0.9)
            _polyline(painter, [(9.0, y), (19.2, y)])
    elif name == "file":
        _polyline(painter, [(6.2, 3.6), (13.8, 3.6), (18.4, 8.2), (18.4, 20.4), (6.2, 20.4), (6.2, 3.6)])
        _polyline(painter, [(13.8, 3.6), (13.8, 8.2), (18.4, 8.2)])
        _polyline(painter, [(9.2, 12.4), (15.4, 12.4)])
        _polyline(painter, [(9.2, 15.8), (13.8, 15.8)])
    elif name == "shield":
        path = QPainterPath()
        path.moveTo(12.0, 3.0)
        path.lineTo(19.4, 6.0)
        path.lineTo(19.4, 11.6)
        path.cubicTo(19.4, 16.0, 16.4, 19.4, 12.0, 21.0)
        path.cubicTo(7.6, 19.4, 4.6, 16.0, 4.6, 11.6)
        path.lineTo(4.6, 6.0)
        path.closeSubpath()
        painter.drawPath(path)
        _polyline(painter, [(9.0, 12.0), (11.2, 14.2), (15.0, 10.0)])
    elif name == "compass":
        _circle(painter, 12.0, 12.0, 8.6)
        _polyline(painter, [(15.4, 8.6), (13.6, 13.6), (8.6, 15.4), (10.4, 10.4), (15.4, 8.6)])
    elif name == "clock":
        _circle(painter, 12.0, 12.0, 8.6)
        _polyline(painter, [(12.0, 7.2), (12.0, 12.2), (15.6, 14.2)])
    else:  # generic dot-in-ring fallback keeps unknown keys harmless
        _circle(painter, 12.0, 12.0, 8.2)
        _circle(painter, 12.0, 12.0, 2.2)
    painter.restore()


class GlyphIcon(QWidget):
    """Standalone glyph widget (transparent background)."""

    def __init__(self, kind: str = "inbox", size: int = 20, color: str | None = None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._kind = kind
        self._size = size
        self._color = color
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_kind(self, kind: str) -> None:
        if kind != self._kind:
            self._kind = kind
            self.update()

    def set_color(self, color: str | None) -> None:
        self._color = color
        self.update()

    def kind(self) -> str:
        return self._kind

    def paintEvent(self, _event) -> None:  # noqa: N802
        painter = QPainter(self)
        paint_glyph(painter, self._kind, QRectF(self.rect()), QColor(resolve_color(self._color)))
        painter.end()


class IconBadge(QWidget):
    """Rounded soft-tinted square holding a glyph."""

    def __init__(self, kind: str = "inbox", tone: str = "neutral", size: int = 44,
                 radius: int | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._kind = kind
        self._tone = tone
        self._size = size
        self._radius = radius if radius is not None else max(8, size // 4)
        self._glyph_scale = 0.5
        self.setFixedSize(size, size)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)

    def set_kind(self, kind: str, tone: str | None = None) -> None:
        self._kind = kind
        if tone is not None:
            self._tone = tone
        self.update()

    def kind(self) -> str:
        return self._kind

    def kind(self) -> str:
        return self._kind

    def set_tone(self, tone: str) -> None:
        self._tone = tone
        self.update()

    def apply_theme(self) -> None:
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        fg, bg = tone_colors(self._tone)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.0, 0.0, self.width(), self.height())
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(bg))
        painter.drawRoundedRect(rect, self._radius, self._radius)
        inner = self._size * self._glyph_scale
        glyph_rect = QRectF(
            (self.width() - inner) / 2.0, (self.height() - inner) / 2.0, inner, inner
        )
        paint_glyph(painter, self._kind, glyph_rect, QColor(fg))
        painter.end()


__all__ = ["GlyphIcon", "IconBadge", "paint_glyph", "resolve_color", "tone_colors"]
