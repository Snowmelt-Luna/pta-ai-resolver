"""Unified, theme-aware toast notifications stacked under the top bar.

Replaces the default ``InfoBar`` look with the app's own design tokens and
vector glyphs.  Toasts never steal focus, fade in/out and dismiss themselves.
"""

from __future__ import annotations

from PyQt6.QtCore import (
    QAbstractAnimation,
    QEasingCurve,
    QEvent,
    QPropertyAnimation,
    Qt,
    QTimer,
    pyqtSignal,
)
from PyQt6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.infra.logger import logger
from app.ui.theme.tokens import RADIUS_MD, palette
from app.ui.widgets.components import style_label
from app.ui.widgets.glyphs import IconBadge

_KINDS: dict[str, tuple[str, str, int]] = {
    "success": ("check", "success", 2600),
    "info": ("info", "info", 2800),
    "warning": ("alert", "warning", 3400),
    "error": ("error", "danger", 4200),
}

_MAX_VISIBLE = 4


class ToastCard(QFrame):
    closed = pyqtSignal(object)

    def __init__(self, kind: str, title: str, content: str = "", duration: int | None = None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._kind = kind if kind in _KINDS else "info"
        icon, tone, default_ms = _KINDS[self._kind]
        self._duration = int(duration if duration is not None else default_ms)
        self._closing = False
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.setMaximumWidth(440)
        self.setMinimumWidth(280)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 11, 16, 11)
        layout.setSpacing(10)

        self.badge = IconBadge(icon, tone, 28, radius=8, parent=self)
        texts = QVBoxLayout()
        texts.setContentsMargins(0, 0, 0, 0)
        texts.setSpacing(2)
        self.title_label = QLabel(title, self)
        self.title_label.setWordWrap(True)
        self.content_label = QLabel(content or "", self)
        self.content_label.setWordWrap(True)
        self.content_label.setVisible(bool(content))
        self.content_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        texts.addWidget(self.title_label)
        texts.addWidget(self.content_label)
        layout.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(texts, 1)

        self._effect = QGraphicsOpacityEffect(self)
        self._effect.setOpacity(0.0)
        self.setGraphicsEffect(self._effect)
        self._anim = QPropertyAnimation(self._effect, b"opacity", self)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.finished.connect(self._on_anim_finished)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.dismiss)
        self.apply_theme()

    # ---------------------------------------------------------------- theme
    def apply_theme(self) -> None:
        pal = palette()
        self.setStyleSheet(
            f"ToastCard {{ background: {pal.surface}; border: 1px solid {pal.border}; "
            f"border-radius: {RADIUS_MD + 2}px; }}"
        )
        style_label(self.title_label, color=pal.text, size=12, weight=700, wrap=True)
        style_label(self.content_label, color=pal.text_secondary, size=12, wrap=True)
        self.badge.apply_theme()

    # ------------------------------------------------------------ lifecycle
    def start(self) -> None:
        self._fade(0.0, 1.0, 160)
        self._timer.start(self._duration)

    def dismiss(self) -> None:
        if self._closing:
            return
        self._closing = True
        self._timer.stop()
        self._fade(self._effect.opacity(), 0.0, 150)

    def dismiss_now(self) -> None:
        self._timer.stop()
        self._anim.stop()
        self.closed.emit(self)

    def _fade(self, start: float, end: float, ms: int) -> None:
        self._anim.stop()
        self._anim.setDuration(ms)
        self._anim.setStartValue(float(start))
        self._anim.setEndValue(float(end))
        self._anim.start(QAbstractAnimation.DeletionPolicy.KeepWhenStopped)

    def _on_anim_finished(self) -> None:
        if self._closing and self._effect.opacity() <= 0.02:
            self.closed.emit(self)

    def enterEvent(self, event) -> None:  # noqa: N802
        if not self._closing:
            self._timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        if not self._closing:
            self._timer.start(1400)
        super().leaveEvent(event)


class ToastHost(QWidget):
    """Transparent overlay that stacks toasts at the top-center of its window."""

    def __init__(self, parent: QWidget, top_margin: int = 68) -> None:
        super().__init__(parent)
        self._parent = parent
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, top_margin, 0, 0)
        layout.setSpacing(8)
        layout.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self._layout = layout
        self._toasts: list[ToastCard] = []
        parent.installEventFilter(self)
        self.setGeometry(parent.rect())
        self.hide()

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if watched is self._parent and event.type() in (
            QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.LayoutRequest
        ):
            self.setGeometry(self._parent.rect())
            if self._toasts:
                self.raise_()
        return super().eventFilter(watched, event)

    def show_toast(self, kind: str, title: str, content: str = "", duration: int | None = None) -> ToastCard:
        while len(self._toasts) >= _MAX_VISIBLE:
            oldest = self._toasts[0]
            self._remove(oldest)
            oldest.dismiss_now()
        card = ToastCard(kind, title, content, duration, self)
        card.closed.connect(self._remove)
        self._toasts.append(card)
        self._layout.addWidget(card, 0, Qt.AlignmentFlag.AlignHCenter)
        self.setGeometry(self._parent.rect())
        self.show()
        self.raise_()
        card.show()
        card.start()
        return card

    def _remove(self, card: ToastCard) -> None:
        if card not in self._toasts:
            return
        self._toasts.remove(card)
        self._layout.removeWidget(card)
        card.hide()
        card.setParent(None)
        card.deleteLater()
        if not self._toasts:
            self.hide()

    def clear(self) -> None:
        for card in list(self._toasts):
            self._remove(card)


def toast(parent, kind: str, title: str, content: str = "", duration: int | None = None) -> None:
    """Show a toast on the window that owns ``parent`` (safe to call from anywhere)."""
    if parent is None:
        return
    target = parent.window() if isinstance(parent, QWidget) else parent
    if target is None:
        return
    try:
        host = getattr(target, "_toast_host", None)
        if host is None or not isinstance(host, ToastHost):
            host = ToastHost(target)
            setattr(target, "_toast_host", host)
        host.show_toast(kind, title, content, duration)
    except RuntimeError:
        pass
    except Exception as exc:  # noqa: BLE001 - a toast failure must never break the action
        logger.debug("提示条显示失败: %s", exc)


def toast_success(parent, title: str, content: str = "") -> None:
    toast(parent, "success", title, content)


def toast_info(parent, title: str, content: str = "") -> None:
    toast(parent, "info", title, content)


def toast_warning(parent, title: str, content: str = "") -> None:
    toast(parent, "warning", title, content)


def toast_error(parent, title: str, content: str = "") -> None:
    toast(parent, "error", title, content)


__all__ = ["ToastCard", "ToastHost", "toast", "toast_error", "toast_info", "toast_success", "toast_warning"]
