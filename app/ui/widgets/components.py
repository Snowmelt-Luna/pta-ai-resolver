"""Reusable custom-painted building blocks for the redesigned pages.

Every widget exposes ``apply_theme()`` so a theme switch simply walks the widget
tree via :func:`refresh_theme`.
"""

from __future__ import annotations

from PyQt6.QtCore import QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QCursor, QFont, QPainter, QPalette
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.ui.theme.tokens import (
    FONT_MONO,
    RADIUS_LG,
    RADIUS_MD,
    RADIUS_SM,
    SPACE_MD,
    font_stack,
    palette,
    scrollbar_qss,
    tone,
)
from app.ui.widgets.glyphs import IconBadge

_FONT_STACK_UI = font_stack()


def refresh_font_stack() -> None:
    """Refresh the cached CSS stack after ``load_ui_fonts()`` has run."""
    global _FONT_STACK_UI
    _FONT_STACK_UI = font_stack()


def style_label(
    label: QLabel,
    *,
    color: str,
    size: int = 13,
    weight: int = 400,
    mono: bool = False,
    wrap: bool = False,
) -> None:
    family = f"font-family: '{FONT_MONO}', Consolas, monospace;" if mono else f"font-family: {_FONT_STACK_UI};"
    label.setStyleSheet(
        f"color: {color}; font-size: {size}px; font-weight: {weight}; {family} "
        "background: transparent; border: none; padding: 0;"
    )
    if wrap:
        label.setWordWrap(True)


def refresh_theme(root: QWidget) -> None:
    """Re-run ``apply_theme`` on ``root`` and every descendant that defines it."""
    for widget in [root, *root.findChildren(QWidget)]:
        fn = getattr(widget, "apply_theme", None)
        if callable(fn):
            try:
                fn()
            except RuntimeError:
                pass


def refresh_children(root: QWidget) -> None:
    """Re-run ``apply_theme`` on descendants only (for containers that style themselves)."""
    for widget in root.findChildren(QWidget):
        fn = getattr(widget, "apply_theme", None)
        if callable(fn):
            try:
                fn()
            except RuntimeError:
                pass


class ElideLabel(QLabel):
    """Single-line label that elides its text with an ellipsis when space runs out."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._full = text
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        self.setText(text)
        self.setToolTip(text)

    def setFullText(self, text: str) -> None:
        self._full = text or ""
        self.setToolTip(self._full)
        self._elide()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(160, self.fontMetrics().height() + 4)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(24, self.fontMetrics().height())

    def full_text(self) -> str:
        return self._full

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        width = max(20, self.width())
        self.setText(self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, width))


class ClickableRow(QWidget):
    """Row that behaves like a link: hover highlight, pointing cursor, clicked signal."""

    clicked = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hover = False
        self.apply_theme()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def apply_theme(self) -> None:
        pal = palette()
        bg = pal.hover if self._hover else "transparent"
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"ClickableRow {{ background: {bg}; border: none; border-radius: {RADIUS_MD}px; }}")


class PageScroll(QScrollArea):
    """Vertical scroll area that paints the page background explicitly."""

    def __init__(self, parent: QWidget | None = None, margins: tuple[int, int, int, int] = (28, 24, 28, 28),
                 spacing: int = 16, surface: bool = False) -> None:
        super().__init__(parent)
        self._surface = surface
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.content = QWidget()
        self.content.setObjectName("pageContent")
        self.body = QVBoxLayout(self.content)
        self.body.setContentsMargins(*margins)
        self.body.setSpacing(spacing)
        self.setWidget(self.content)
        self.apply_theme()

    def apply_theme(self) -> None:
        pal = palette()
        color = pal.surface if self._surface else pal.bg
        self.setStyleSheet(
            f"PageScroll {{ background: {color}; border: none; }}"
            f"QWidget#pageContent {{ background: {color}; }}"
            + scrollbar_qss()
        )
        viewport = self.viewport()
        viewport.setAutoFillBackground(True)
        vp_palette = viewport.palette()
        vp_palette.setColor(QPalette.ColorRole.Window, QColor(color))
        viewport.setPalette(vp_palette)


class Card(QFrame):
    """Rounded surface container with a hairline border."""

    def __init__(self, parent: QWidget | None = None, padding: int = 16, radius: int = RADIUS_LG,
                 surface: str = "surface") -> None:
        super().__init__(parent)
        self._radius = radius
        self._surface = surface
        self._padding = padding
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(padding, padding, padding, padding)
        self.body.setSpacing(SPACE_MD)
        Card.apply_theme(self)

    def apply_theme(self) -> None:
        pal = palette()
        bg = pal.surface if self._surface == "surface" else pal.surface_alt
        cls = type(self).__name__
        self.setStyleSheet(
            f"{cls} {{ background: {bg}; border: 1px solid {pal.border}; border-radius: {self._radius}px; }}"
        )


class Divider(QFrame):
    def __init__(self, parent: QWidget | None = None, vertical: bool = False) -> None:
        super().__init__(parent)
        self._vertical = vertical
        if vertical:
            self.setFixedWidth(1)
            self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        else:
            self.setFixedHeight(1)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.apply_theme()

    def apply_theme(self) -> None:
        pal = palette()
        self.setStyleSheet(f"Divider {{ background: {pal.border}; border: none; }}")
        self.setFixedHeight(1) if not self._vertical else self.setFixedWidth(1)


class PageHeader(QWidget):
    def __init__(self, title: str, subtitle: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(10)
        self.title_label = QLabel(title, self)
        top.addWidget(self.title_label)
        top.addStretch(1)
        self._actions = QHBoxLayout()
        self._actions.setSpacing(8)
        top.addLayout(self._actions)
        layout.addLayout(top)

        self.subtitle_label = QLabel(subtitle, self)
        self.subtitle_label.setVisible(bool(subtitle))
        layout.addWidget(self.subtitle_label)
        self.apply_theme()

    def add_action(self, widget: QWidget) -> None:
        self._actions.addWidget(widget)

    def set_subtitle(self, text: str) -> None:
        self.subtitle_label.setText(text)
        self.subtitle_label.setVisible(bool(text))

    def apply_theme(self) -> None:
        pal = palette()
        style_label(self.title_label, color=pal.text, size=22, weight=700)
        style_label(self.subtitle_label, color=pal.text_secondary, size=12)


class StatusPill(QLabel):
    def __init__(self, text: str = "", kind: str = "neutral", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._kind = kind
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFixedHeight(22)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.apply_theme()

    def set_tone(self, kind: str, text: str | None = None) -> None:
        self._kind = kind
        if text is not None:
            self.setText(text)
        self.apply_theme()

    def apply_theme(self) -> None:
        t = tone(self._kind)
        self.setStyleSheet(
            f"QLabel {{ background: {t.bg}; color: {t.fg}; border: none; border-radius: 11px; "
            "padding: 0 9px; font-size: 11px; font-weight: 600; }"
        )


class MetricTile(Card):
    def __init__(self, label: str, value: str = "—", hint: str = "",
                 parent: QWidget | None = None) -> None:
        super().__init__(parent, padding=16)
        self.body.setSpacing(6)
        self.label = QLabel(label, self)
        self.value = QLabel(value, self)
        self.hint = QLabel(hint, self)
        self.body.addWidget(self.label)
        self.body.addWidget(self.value)
        self.body.addWidget(self.hint)
        self.apply_theme()

    def set_value(self, value: str, hint: str | None = None) -> None:
        self.value.setText(value)
        if hint is not None:
            self.hint.setText(hint)

    def apply_theme(self) -> None:
        super().apply_theme()
        pal = palette()
        style_label(self.label, color=pal.text_secondary, size=12)
        style_label(self.value, color=pal.text, size=26, weight=700)
        style_label(self.hint, color=pal.text_tertiary, size=11)


class ProgressBar(QWidget):
    """Thin rounded progress bar."""

    def __init__(self, parent: QWidget | None = None, height: int = 6,
                 color: str | None = None) -> None:
        super().__init__(parent)
        self._value = 0.0
        self._height = height
        self._color = color
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_value(self, value: float) -> None:
        self._value = max(0.0, min(1.0, float(value or 0.0)))
        self.update()

    def set_color(self, color: str | None) -> None:
        self._color = color
        self.update()

    def apply_theme(self) -> None:
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        pal = palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect())
        radius = rect.height() / 2
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(pal.track))
        painter.drawRoundedRect(rect, radius, radius)
        if self._value > 0:
            width = max(rect.height(), rect.width() * self._value)
            fill = QRectF(rect.x(), rect.y(), width, rect.height())
            painter.setBrush(QColor(self._color or pal.accent))
            painter.drawRoundedRect(fill, radius, radius)
        painter.end()


class FlatButton(QPushButton):
    """Compact button with five visual variants (primary/secondary/ghost/danger/link)."""

    def __init__(self, text: str = "", variant: str = "secondary",
                 parent: QWidget | None = None, small: bool = False) -> None:
        super().__init__(text, parent)
        self._variant = variant
        self._small = small
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setFixedHeight(28 if small else 34)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.apply_theme()

    def set_variant(self, variant: str) -> None:
        if variant != self._variant:
            self._variant = variant
            self.apply_theme()

    def apply_theme(self) -> None:
        pal = palette()
        v = self._variant
        pad = "padding: 0 10px;" if self._small else "padding: 0 14px;"
        radius = RADIUS_MD if not self._small else RADIUS_SM
        if v == "primary":
            bg, fg = pal.accent, pal.on_accent
            hover, pressed = pal.accent_hover, pal.accent_pressed
            border = "1px solid transparent"
            disabled_bg, disabled_fg = pal.track, pal.text_tertiary
        elif v == "danger-solid":
            bg = pal.danger
            fg = "#FFFFFF" if pal.name == "light" else "#1B0D0E"
            hover, pressed = pal.danger, pal.danger
            border = "1px solid transparent"
            disabled_bg, disabled_fg = pal.track, pal.text_tertiary
        elif v == "danger":
            bg, fg = pal.danger_soft, pal.danger
            hover, pressed = pal.danger_soft, pal.danger_soft
            border = f"1px solid {pal.danger}"
            disabled_bg, disabled_fg = pal.surface_alt, pal.text_tertiary
        elif v == "ghost":
            bg, fg = "transparent", pal.text_secondary
            hover, pressed = pal.hover, pal.surface_alt
            border = "1px solid transparent"
            disabled_bg, disabled_fg = "transparent", pal.text_tertiary
        elif v == "link":
            bg, fg = "transparent", pal.accent
            hover, pressed = "transparent", "transparent"
            border = "1px solid transparent"
            disabled_bg, disabled_fg = "transparent", pal.text_tertiary
        else:  # secondary
            bg, fg = pal.surface, pal.text
            hover, pressed = pal.hover, pal.surface_alt
            border = f"1px solid {pal.border_strong}"
            disabled_bg, disabled_fg = pal.surface_alt, pal.text_tertiary
        self.setStyleSheet(
            f"FlatButton {{ background: {bg}; color: {fg}; border: {border}; border-radius: {radius}px; "
            f"{pad} font-size: 12px; font-weight: 600; outline: none; }}"
            f"FlatButton:hover {{ background: {hover}; }}"
            f"FlatButton:pressed {{ background: {pressed}; }}"
            f"FlatButton:disabled {{ background: {disabled_bg}; color: {disabled_fg}; "
            f"border: 1px solid {pal.border}; }}"
        )


class FilterChip(QPushButton):
    def __init__(self, text: str, key: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.key = key or text
        self.setCheckable(True)
        self.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        self.setFixedHeight(28)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.apply_theme()

    def apply_theme(self) -> None:
        pal = palette()
        self.setStyleSheet(
            f"FilterChip {{ background: transparent; color: {pal.text_secondary}; "
            f"border: 1px solid {pal.border}; border-radius: 14px; padding: 0 11px; "
            "font-size: 12px; font-weight: 500; outline: none; }"
            f"FilterChip:hover {{ background: {pal.hover}; color: {pal.text}; }}"
            f"FilterChip:checked {{ background: {pal.accent_soft}; color: {pal.accent}; "
            f"border: 1px solid {pal.accent}; font-weight: 600; }}"
        )


class EmptyState(QWidget):
    """Illustrated empty placeholder: badge + title + hint + optional actions.

    Use ``compact=True`` inside dense cards; the regular variant is used for full
    panes (problem list, history table, statement area).  Call :meth:`set_message`
    and :meth:`set_action` to reuse one instance across different empty reasons.
    """

    def __init__(
        self,
        title: str,
        hint: str = "",
        action_text: str = "",
        parent: QWidget | None = None,
        *,
        icon: str = "inbox",
        tone: str = "neutral",
        compact: bool = False,
        action=None,
        secondary_text: str = "",
        on_secondary=None,
    ) -> None:
        super().__init__(parent)
        self._compact = compact
        self._tone = tone

        layout = QVBoxLayout(self)
        pad_h = 12 if compact else 20
        pad_v = 10 if compact else 28
        layout.setContentsMargins(pad_h, pad_v, pad_h, pad_v)
        layout.setSpacing(0)
        layout.addStretch(1)

        badge_size = 40 if compact else 56
        self.badge = IconBadge(icon, tone, badge_size, parent=self)
        layout.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addSpacing(8 if compact else 14)

        self.title_label = QLabel(title, self)
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title_label.setWordWrap(True)
        layout.addWidget(self.title_label)

        self.hint_label = QLabel(hint, self)
        self.hint_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint_label.setWordWrap(True)
        # Keep the label as a plain full-width layout item: forcing an alignment flag or a
        # maximum width makes QLayout size it from the single-line sizeHint, which clips
        # wrapped text into a thin strip.
        self.hint_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.hint_label.setVisible(bool(hint))
        layout.addSpacing(4)
        layout.addWidget(self.hint_label)

        self._actions = QWidget(self)
        self._actions_layout = QHBoxLayout(self._actions)
        self._actions_layout.setContentsMargins(0, 0, 0, 0)
        self._actions_layout.setSpacing(8)
        self._actions_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.action: FlatButton | None = None
        self.secondary: FlatButton | None = None
        if action_text:
            self.set_action(action_text, action, secondary_text, on_secondary)
        self._actions.setVisible(bool(action_text))
        layout.addSpacing(12 if not compact else 8)
        layout.addWidget(self._actions, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)
        self.apply_theme()

    # ------------------------------------------------------------------ api
    def set_message(self, title: str, hint: str = "", icon: str | None = None,
                    tone: str | None = None) -> None:
        self.title_label.setText(title)
        self.hint_label.setText(hint)
        self.hint_label.setVisible(bool(hint))
        if icon is not None or tone is not None:
            self._tone = tone or self._tone
            self.badge.set_kind(icon or self.badge.kind(), self._tone)

    def set_action(self, text: str, callback=None, secondary_text: str = "", on_secondary=None) -> None:
        while self._actions_layout.count():
            item = self._actions_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self.action = None
        self.secondary = None
        if text:
            self.action = FlatButton(text, "primary", self._actions, small=True)
            if callable(callback):
                self.action.clicked.connect(lambda _=False: callback())
            self._actions_layout.addWidget(self.action)
        if secondary_text:
            self.secondary = FlatButton(secondary_text, "ghost", self._actions, small=True)
            if callable(on_secondary):
                self.secondary.clicked.connect(lambda _=False: on_secondary())
            self._actions_layout.addWidget(self.secondary)
        self._actions.setVisible(bool(text or secondary_text))
        if self.action is not None:
            self.action.show()
        if self.secondary is not None:
            self.secondary.show()
        self._actions.show()

    # ---------------------------------------------------------------- theme
    def apply_theme(self) -> None:
        pal = palette()
        if self._compact:
            style_label(self.title_label, color=pal.text, size=13, weight=600, wrap=True)
            style_label(self.hint_label, color=pal.text_tertiary, size=12, wrap=True)
        else:
            style_label(self.title_label, color=pal.text, size=15, weight=700, wrap=True)
            style_label(self.hint_label, color=pal.text_secondary, size=12, wrap=True)
        self.badge.apply_theme()
        if self.action is not None:
            self.action.apply_theme()
        if self.secondary is not None:
            self.secondary.apply_theme()


class SegmentedControl(QWidget):
    changed = pyqtSignal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(3, 3, 3, 3)
        self._layout.setSpacing(2)
        self._layout.setAlignment(Qt.AlignmentFlag.AlignLeft)
        self._buttons: dict[str, QPushButton] = {}
        self._current = ""
        self.apply_theme()

    def add_item(self, key: str, text: str) -> QPushButton:
        button = QPushButton(text, self)
        button.setCheckable(True)
        button.setCursor(QCursor(Qt.CursorShape.PointingHandCursor))
        button.setFixedHeight(28)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.clicked.connect(lambda _=False, k=key: self.set_current(k, emit=True))
        self._buttons[key] = button
        self._layout.addWidget(button)
        self.apply_theme()
        return button

    def set_current(self, key: str, emit: bool = False) -> None:
        if key not in self._buttons:
            return
        self._current = key
        for k, button in self._buttons.items():
            button.blockSignals(True)
            button.setChecked(k == key)
            button.blockSignals(False)
        if emit:
            self.changed.emit(key)

    def current(self) -> str:
        return self._current

    def apply_theme(self) -> None:
        pal = palette()
        self.setStyleSheet(
            f"SegmentedControl {{ background: {pal.surface_alt}; border: 1px solid {pal.border}; "
            f"border-radius: {RADIUS_MD + 1}px; }}"
            "SegmentedControl QPushButton { background: transparent; border: none; "
            f"border-radius: {RADIUS_SM}px; padding: 0 14px; color: {pal.text_secondary}; "
            "font-size: 12px; font-weight: 500; outline: none; }"
            "SegmentedControl QPushButton:hover { color: " + pal.text + "; }"
            "SegmentedControl QPushButton:checked { background: " + pal.surface + "; color: "
            + pal.text + "; font-weight: 600; }"
        )


class MonoBlock(QLabel):
    """Selectable, monospaced text block (outputs, logs, diffs)."""

    def __init__(self, text: str = "", parent: QWidget | None = None, tone_color: str | None = None) -> None:
        super().__init__(text, parent)
        self._tone_color = tone_color
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.setWordWrap(True)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.setFont(QFont(FONT_MONO, 9))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self.apply_theme()

    def set_tone(self, color: str | None) -> None:
        self._tone_color = color
        self.apply_theme()

    def apply_theme(self) -> None:
        pal = palette()
        color = self._tone_color or pal.text
        self.setStyleSheet(
            f"MonoBlock {{ background: {pal.code_bg}; color: {color}; "
            f"border: 1px solid {pal.code_border}; border-radius: {RADIUS_SM}px; "
            "padding: 8px 10px; font-size: 12px; }"
        )


def clear_layout(layout) -> None:
    """Remove and schedule deletion of every widget in ``layout`` (keeps layout reusable)."""
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.hide()
            widget.setParent(None)
            widget.deleteLater()
        else:
            child = item.layout()
            if child is not None:
                clear_layout(child)
