"""Reusable presentational components built on top of design tokens.

Every component restyles itself when the application theme flips, so pages can
simply emit ``apply_theme()`` without knowing colour details.
"""

from __future__ import annotations

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPainterPath, QPixmap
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
    FS_BODY,
    FS_CAPTION,
    FS_MICRO,
    FS_SUBTITLE,
    FS_TITLE,
    FONT_MONO,
    FONT_UI,
    RADIUS_LG,
    RADIUS_MD,
    RADIUS_SM,
    SPACE_LG,
    SPACE_MD,
    SPACE_SM,
    SPACE_XL,
    SPACE_XS,
    palette,
    status_style,
)


def _qss(widget: QWidget, text: str) -> None:
    """Re-polish a widget after its stylesheet changed."""
    widget.setStyleSheet(text)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


class Card(QFrame):
    """Flat surface with hairline border and rounded corners."""

    def __init__(self, parent: QWidget | None = None, padding: int = SPACE_LG) -> None:
        super().__init__(parent)
        self._padding = padding
        self.setObjectName("card")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(padding, padding, padding, padding)
        self.layout_.setSpacing(SPACE_SM)
        if type(self) is Card:
            self.apply_theme()

    def apply_theme(self) -> None:
        pal = palette()
        _qss(
            self,
            f"QFrame#card {{ background: {pal.surface}; border: 1px solid {pal.border}; "
            f"border-radius: {RADIUS_LG}px; }}",
        )


class PageHeader(QWidget):
    """Page title + optional subtitle with a right-aligned action slot."""

    def __init__(self, title: str, subtitle: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE_MD)

        texts = QVBoxLayout()
        texts.setSpacing(2)
        self.title_label = QLabel(title, self)
        self.title_label.setFont(QFont(FONT_UI, 16, QFont.Weight.DemiBold))
        texts.addWidget(self.title_label)

        self.subtitle_label = QLabel(subtitle, self)
        self.subtitle_label.setFont(QFont(FONT_UI, 9))
        self.subtitle_label.setVisible(bool(subtitle))
        texts.addWidget(self.subtitle_label)
        layout.addLayout(texts, 1)

        self.actions = QHBoxLayout()
        self.actions.setSpacing(SPACE_SM)
        layout.addLayout(self.actions)
        self.apply_theme()

    def add_action(self, widget: QWidget) -> None:
        self.actions.addWidget(widget)

    def set_subtitle(self, text: str) -> None:
        self.subtitle_label.setText(text)
        self.subtitle_label.setVisible(bool(text))

    def apply_theme(self) -> None:
        pal = palette()
        self.title_label.setStyleSheet(f"color: {pal.text}; background: transparent;")
        self.subtitle_label.setStyleSheet(f"color: {pal.text_tertiary}; background: transparent;")


class SectionLabel(QLabel):
    """Small uppercase-ish section heading with muted colour."""

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setFont(QFont(FONT_UI, 9, QFont.Weight.DemiBold))
        self.apply_theme()

    def apply_theme(self) -> None:
        self.setStyleSheet(f"color: {palette().text_tertiary}; background: transparent;")


class StatusPill(QLabel):
    """Compact rounded status badge driven by semantic tokens."""

    def __init__(self, kind: str = "unattempted", text: str | None = None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._kind = kind
        self._text = text
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFont(QFont(FONT_UI, 8, QFont.Weight.DemiBold))
        self.setFixedHeight(20)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.set_kind(kind, text)

    def set_kind(self, kind: str, text: str | None = None) -> None:
        self._kind = kind
        self._text = text
        label, fg, bg = status_style(kind)
        self.setText(text if text is not None else label)
        self.setStyleSheet(
            f"QLabel {{ color: {fg}; background: {bg}; border-radius: 10px; "
            f"padding: 2px 9px; font-size: {FS_MICRO}px; }}"
        )

    def apply_theme(self) -> None:
        self.set_kind(self._kind, self._text)


class MetricTile(QFrame):
    """Compact metric: muted caption above a large tabular number."""

    def __init__(self, caption: str, value: str = "0", hint: str = "",
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("metricTile")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE_LG, SPACE_MD, SPACE_LG, SPACE_MD)
        layout.setSpacing(2)

        self.caption_label = QLabel(caption, self)
        self.caption_label.setFont(QFont(FONT_UI, 9))
        self.value_label = QLabel(value, self)
        self.value_label.setFont(QFont(FONT_UI, 20, QFont.Weight.DemiBold))
        self.hint_label = QLabel(hint, self)
        self.hint_label.setFont(QFont(FONT_UI, 8))
        self.hint_label.setVisible(bool(hint))

        layout.addWidget(self.caption_label)
        layout.addWidget(self.value_label)
        layout.addWidget(self.hint_label)
        self.apply_theme()

    def set_value(self, value: str, hint: str = "") -> None:
        self.value_label.setText(value)
        if hint:
            self.hint_label.setText(hint)
            self.hint_label.setVisible(True)

    def apply_theme(self) -> None:
        pal = palette()
        _qss(
            self,
            f"QFrame#metricTile {{ background: {pal.surface_alt}; border: 1px solid {pal.border}; "
            f"border-radius: {RADIUS_MD}px; }}",
        )
        self.caption_label.setStyleSheet(f"color: {pal.text_tertiary}; background: transparent;")
        self.value_label.setStyleSheet(f"color: {pal.text}; background: transparent;")
        self.hint_label.setStyleSheet(f"color: {pal.text_tertiary}; background: transparent;")


class FlatButton(QPushButton):
    """Button with three visual weights: primary / secondary / ghost."""

    def __init__(self, text: str, variant: str = "secondary", icon=None,
                 parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self._variant = variant
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFont(QFont(FONT_UI, 9, QFont.Weight.DemiBold if variant == "primary" else QFont.Weight.Normal))
        self.setFixedHeight(32)
        if icon is not None:
            self.setIcon(icon)
            self.setIconSize(QSize(14, 14))
        self.apply_theme()

    def set_variant(self, variant: str) -> None:
        self._variant = variant
        self.apply_theme()

    def apply_theme(self) -> None:
        pal = palette()
        radius = RADIUS_MD
        if self._variant == "primary":
            normal = (
                f"QPushButton {{ background: {pal.accent}; color: #FFFFFF; border: none; "
                f"border-radius: {radius}px; padding: 0 14px; }}"
                f"QPushButton:hover {{ background: {pal.info}; }}"
                f"QPushButton:disabled {{ background: {pal.border_strong}; color: {pal.text_tertiary}; }}"
            )
        elif self._variant == "ghost":
            normal = (
                f"QPushButton {{ background: transparent; color: {pal.text_secondary}; border: none; "
                f"border-radius: {radius}px; padding: 0 10px; }}"
                f"QPushButton:hover {{ background: {pal.hover}; color: {pal.text}; }}"
                f"QPushButton:disabled {{ color: {pal.text_tertiary}; }}"
            )
        elif self._variant == "danger":
            normal = (
                f"QPushButton {{ background: {pal.danger_soft}; color: {pal.danger}; border: none; "
                f"border-radius: {radius}px; padding: 0 14px; }}"
                f"QPushButton:hover {{ background: {pal.danger}; color: #FFFFFF; }}"
                f"QPushButton:disabled {{ background: {pal.surface_alt}; color: {pal.text_tertiary}; }}"
            )
        else:
            normal = (
                f"QPushButton {{ background: {pal.surface}; color: {pal.text}; border: 1px solid {pal.border}; "
                f"border-radius: {radius}px; padding: 0 14px; }}"
                f"QPushButton:hover {{ background: {pal.hover}; border-color: {pal.border_strong}; }}"
                f"QPushButton:disabled {{ color: {pal.text_tertiary}; background: {pal.surface_alt}; }}"
            )
        _qss(self, normal)


class FilterChip(QPushButton):
    """Toggleable pill used for status filters."""

    def __init__(self, text: str, key: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.key = key
        self._active = False
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFont(QFont(FONT_UI, 9))
        self.setFixedHeight(28)
        self.clicked.connect(lambda: self.set_active(True))
        self.apply_theme()

    def set_active(self, active: bool) -> None:
        self._active = active
        self.apply_theme()

    def apply_theme(self) -> None:
        pal = palette()
        if self._active:
            style = (
                f"QPushButton {{ background: {pal.accent_soft}; color: {pal.accent}; border: none; "
                f"border-radius: 14px; padding: 0 12px; font-weight: 600; }}"
            )
        else:
            style = (
                f"QPushButton {{ background: transparent; color: {pal.text_secondary}; "
                f"border: 1px solid {pal.border}; border-radius: 14px; padding: 0 12px; }}"
                f"QPushButton:hover {{ background: {pal.hover}; color: {pal.text}; }}"
            )
        _qss(self, style)


class CodeBlock(QFrame):
    """Monospace read-only block with a copy affordance in the header."""

    def __init__(self, text: str = "", title: str = "", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("codeBlock")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE_MD, SPACE_SM, SPACE_MD, SPACE_MD)
        layout.setSpacing(SPACE_XS)

        if title:
            head = QHBoxLayout()
            head.setSpacing(SPACE_SM)
            self.title_label = QLabel(title, self)
            self.title_label.setFont(QFont(FONT_UI, 8, QFont.Weight.DemiBold))
            head.addWidget(self.title_label)
            head.addStretch(1)
            layout.addLayout(head)

        self.body = QLabel(text, self)
        self.body.setFont(QFont(FONT_MONO, 9))
        self.body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.body.setWordWrap(False)
        layout.addWidget(self.body)
        self.apply_theme()

    def set_text(self, text: str) -> None:
        self.body.setText(text)

    def apply_theme(self) -> None:
        pal = palette()
        _qss(
            self,
            f"QFrame#codeBlock {{ background: {pal.code_bg}; border: 1px solid {pal.border}; "
            f"border-radius: {RADIUS_SM}px; }}",
        )
        self.body.setStyleSheet(
            f"color: {pal.text}; background: transparent; font-family: {FONT_MONO};"
        )
        if hasattr(self, "title_label"):
            self.title_label.setStyleSheet(f"color: {pal.text_tertiary}; background: transparent;")


class EmptyState(QWidget):
    """Centered empty placeholder with optional action button."""

    action_clicked = pyqtSignal()

    def __init__(self, title: str, description: str = "", action_text: str = "",
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE_XL, SPACE_XL, SPACE_XL, SPACE_XL)
        layout.setSpacing(SPACE_SM)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.title_label = QLabel(title, self)
        self.title_label.setFont(QFont(FONT_UI, 11, QFont.Weight.DemiBold))
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.desc_label = QLabel(description, self)
        self.desc_label.setFont(QFont(FONT_UI, 9))
        self.desc_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.desc_label.setWordWrap(True)
        self.desc_label.setVisible(bool(description))
        layout.addWidget(self.title_label)
        layout.addWidget(self.desc_label)

        self.action_button = FlatButton(action_text, "secondary", parent=self)
        self.action_button.setVisible(bool(action_text))
        self.action_button.clicked.connect(self.action_clicked.emit)
        layout.addWidget(self.action_button, 0, Qt.AlignmentFlag.AlignHCenter)
        self.apply_theme()

    def apply_theme(self) -> None:
        pal = palette()
        self.title_label.setStyleSheet(f"color: {pal.text}; background: transparent;")
        self.desc_label.setStyleSheet(f"color: {pal.text_tertiary}; background: transparent;")


class LogoMark(QWidget):
    """Paints the application icon as a crisp rounded mark."""

    def __init__(self, size: int = 28, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._size = size
        self._pixmap = QPixmap()
        self.setFixedSize(size, size)
        from app.infra.config import data_dir  # noqa: F401  (keeps import graph shallow)

        candidate = __import__("pathlib").Path(__file__).resolve().parents[2] / "resources" / "app.png"
        if candidate.is_file():
            self._pixmap = QPixmap(str(candidate))

    def paintEvent(self, event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self._pixmap.isNull():
            path = QPainterPath()
            path.addRoundedRect(0, 0, self._size, self._size, self._size * 0.22, self._size * 0.22)
            painter.setClipPath(path)
            painter.drawPixmap(0, 0, self._size, self._size,
                               self._pixmap.scaled(self._size, self._size,
                                                   Qt.AspectRatioMode.KeepAspectRatio,
                                                   Qt.TransformationMode.SmoothTransformation))
        else:
            painter.setBrush(QColor(palette().accent))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(0, 0, self._size, self._size, self._size * 0.22, self._size * 0.22)


class Divider(QFrame):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(1)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.apply_theme()

    def apply_theme(self) -> None:
        self.setStyleSheet(f"background: {palette().border}; border: none;")


class PageScroll(QScrollArea):
    """Scrollable page body whose viewport follows the active palette.

    Qt's default viewport fill is the system window colour, which stays light in
    dark mode and washes out the whole page; this paints the token background
    explicitly and exposes the content widget for page layouts.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.viewport().setAutoFillBackground(False)
        self._content = QWidget(self)
        self._content.setObjectName("pageScrollContent")
        self._content.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setWidget(self._content)
        self._layout = QVBoxLayout(self._content)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)
        self.apply_theme()

    @property
    def content_layout(self) -> QVBoxLayout:
        return self._layout

    def apply_theme(self) -> None:
        pal = palette()
        self.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }"
            f"QWidget#pageScrollContent {{ background: {pal.bg}; }}"
        )
        self.viewport().setStyleSheet(f"background: {pal.bg};")


def apply_page_surface(widget: QWidget) -> None:
    """Paint a page widget with the token background instead of the system colour."""
    pal = palette()
    name = widget.objectName() or "pageSurface"
    widget.setObjectName(name)
    widget.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    widget.setStyleSheet(f"QWidget#{name} {{ background: {pal.bg}; }}")
