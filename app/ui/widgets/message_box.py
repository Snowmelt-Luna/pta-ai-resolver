"""Unified themed message box (frameless card with glyph badge + actions).

All dialogs in the app share this look instead of the native Windows message box:
soft rounded surface, semantic icon badge, selectable message text, optional
scrollable monospace detail block and consistent button variants.
"""

from __future__ import annotations

from PyQt6.QtCore import QPoint, Qt, QTimer
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.ui.theme.tokens import FONT_MONO, RADIUS_LG, palette, scrollbar_qss
from app.ui.widgets.components import FlatButton, style_label
from app.ui.widgets.glyphs import IconBadge

_KIND_STYLE: dict[str, tuple[str, str]] = {
    "info": ("info", "info"),
    "success": ("check", "success"),
    "warning": ("alert", "warning"),
    "error": ("error", "danger"),
    "question": ("question", "accent"),
}


class _Panel(QFrame):
    """Rounded card that also clips its own background cleanly on translucent windows."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._radius = RADIUS_LG + 4
        self.setObjectName("msgPanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

    def apply_theme(self) -> None:
        pal = palette()
        self.setStyleSheet(
            f"QFrame#msgPanel {{ background: {pal.surface}; border: 1px solid {pal.border}; "
            f"border-radius: {self._radius}px; }}"
        )
        self.update()


class MessageBox(QDialog):
    """Themed modal message / confirmation dialog."""

    def __init__(
        self,
        parent: QWidget | None,
        title: str,
        message: str,
        *,
        kind: str = "info",
        detail: str = "",
        confirm_text: str = "确定",
        cancel_text: str = "",
        danger: bool = False,
        width: int = 440,
        copy_text: str = "",
    ) -> None:
        super().__init__(parent)
        self._kind = kind if kind in _KIND_STYLE else "info"
        self._detail = (detail or "").strip()
        self._copy_text = copy_text if copy_text else self._detail
        self._cancel_text = cancel_text
        self._danger = danger
        self._positioned = False
        self._drag_offset: QPoint | None = None

        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(True)
        self.setWindowTitle(title)
        self.setFixedWidth(int(width) + 48)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.setSpacing(0)

        self.panel = _Panel(self)
        outer.addWidget(self.panel)
        self._shadow = QGraphicsDropShadowEffect(self.panel)
        self._shadow.setBlurRadius(36)
        self._shadow.setOffset(0, 10)
        self._shadow.setColor(QColor(0, 0, 0, 90))
        self.panel.setGraphicsEffect(self._shadow)

        body = QVBoxLayout(self.panel)
        body.setContentsMargins(22, 20, 22, 18)
        body.setSpacing(14)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(14)
        icon_name, tone = _KIND_STYLE[self._kind]
        self.badge = IconBadge(icon_name, tone, 42, radius=13, parent=self.panel)
        texts = QVBoxLayout()
        texts.setContentsMargins(0, 0, 0, 0)
        texts.setSpacing(5)
        self.title_label = QLabel(title, self.panel)
        self.title_label.setWordWrap(True)
        self.message_label = QLabel(message or "", self.panel)
        self.message_label.setWordWrap(True)
        self.message_label.setTextFormat(Qt.TextFormat.PlainText)
        self.message_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.message_label.setVisible(bool(message))
        texts.addWidget(self.title_label)
        texts.addWidget(self.message_label)
        header.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignTop)
        header.addLayout(texts, 1)
        body.addLayout(header)

        self.detail_edit: QPlainTextEdit | None = None
        if self._detail:
            self.detail_edit = QPlainTextEdit(self.panel)
            self.detail_edit.setReadOnly(True)
            self.detail_edit.setPlainText(self._detail)
            self.detail_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
            self.detail_edit.setMinimumHeight(132)
            self.detail_edit.setMaximumHeight(190)
            self.detail_edit.setFont(QFont(FONT_MONO, 9))
            body.addWidget(self.detail_edit)

        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 2, 0, 0)
        buttons.setSpacing(8)
        self.copy_button: FlatButton | None = None
        if self._copy_text:
            self.copy_button = FlatButton("复制错误信息" if self._kind == "error" else "复制详情",
                                          "ghost", self.panel, small=True)
            self.copy_button.clicked.connect(self._copy_to_clipboard)
            buttons.addWidget(self.copy_button)
        buttons.addStretch(1)
        self.cancel_button: FlatButton | None = None
        if cancel_text:
            self.cancel_button = FlatButton(cancel_text, "secondary", self.panel)
            self.cancel_button.clicked.connect(self.reject)
            buttons.addWidget(self.cancel_button)
        confirm_variant = "danger-solid" if danger else "primary"
        self.confirm_button = FlatButton(confirm_text, confirm_variant, self.panel)
        self.confirm_button.setDefault(True)
        self.confirm_button.clicked.connect(self.accept)
        buttons.addWidget(self.confirm_button)
        body.addLayout(buttons)

        self._apply_theme()
        self.confirm_button.setFocus(Qt.FocusReason.OtherFocusReason)

    # ---------------------------------------------------------------- theme
    def _apply_theme(self) -> None:
        pal = palette()
        self.panel.apply_theme()
        self._shadow.setColor(QColor(0, 0, 0, 130 if pal.name == "dark" else 70))
        style_label(self.title_label, color=pal.text, size=15, weight=700, wrap=True)
        style_label(self.message_label, color=pal.text_secondary, size=12, wrap=True)
        if self.detail_edit is not None:
            self.detail_edit.setStyleSheet(
                f"QPlainTextEdit {{ background: {pal.code_bg}; color: {pal.text_secondary}; "
                f"border: 1px solid {pal.code_border}; border-radius: 8px; padding: 8px 10px; "
                f"font-family: '{FONT_MONO}', Consolas, monospace; font-size: 12px; "
                f"selection-background-color: {pal.selection}; }}" + scrollbar_qss()
            )
        self.badge.apply_theme()
        if self.copy_button is not None:
            self.copy_button.apply_theme()
        if self.cancel_button is not None:
            self.cancel_button.apply_theme()
        self.confirm_button.apply_theme()

    # ------------------------------------------------------------- behaviour
    def _copy_to_clipboard(self) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is None:
            return
        clipboard.setText(self._copy_text)
        if self.copy_button is not None:
            self.copy_button.setText("已复制")
            QTimer.singleShot(1600, lambda: self._reset_copy_button())

    def _reset_copy_button(self) -> None:
        try:
            if self.copy_button is not None:
                self.copy_button.setText("复制错误信息" if self._kind == "error" else "复制详情")
        except RuntimeError:
            pass

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            if self._cancel_text:
                self.reject()
            else:
                self.accept()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.panel.geometry().contains(event.position().toPoint()):
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag_offset = None
        super().mouseReleaseEvent(event)

    def _center_on_parent(self) -> None:
        parent = self.parentWidget()
        self.adjustSize()
        if parent is not None:
            window = parent.window()
            if window is not None:
                geo = window.frameGeometry()
                self.move(geo.center().x() - self.width() // 2, geo.center().y() - self.height() // 2)
                return
        screen = QApplication.primaryScreen()
        if screen is not None:
            rect = screen.availableGeometry()
            self.move(rect.center().x() - self.width() // 2, rect.center().y() - self.height() // 2)

    def showEvent(self, event) -> None:  # noqa: N802
        if not self._positioned:
            self._positioned = True
            self._center_on_parent()
        super().showEvent(event)

    # ---------------------------------------------------------- convenience
    @classmethod
    def info(cls, parent: QWidget | None, title: str, message: str, detail: str = "") -> int:
        return cls(parent, title, message, kind="info", detail=detail).exec()

    @classmethod
    def success(cls, parent: QWidget | None, title: str, message: str, detail: str = "") -> int:
        return cls(parent, title, message, kind="success", detail=detail).exec()

    @classmethod
    def warning(cls, parent: QWidget | None, title: str, message: str, detail: str = "") -> int:
        return cls(parent, title, message, kind="warning", detail=detail).exec()

    @classmethod
    def error(cls, parent: QWidget | None, title: str, message: str, detail: str = "") -> int:
        return cls(parent, title, message, kind="error", detail=detail, copy_text=detail).exec()

    @classmethod
    def confirm(
        cls,
        parent: QWidget | None,
        title: str,
        message: str,
        *,
        confirm_text: str = "确定",
        cancel_text: str = "取消",
        danger: bool = False,
    ) -> bool:
        dialog = cls(
            parent, title, message,
            kind="warning" if danger else "question",
            confirm_text=confirm_text,
            cancel_text=cancel_text,
            danger=danger,
            width=420,
        )
        return dialog.exec() == QDialog.DialogCode.Accepted


def show_fatal_error(title: str, message: str, detail: str = "") -> None:
    """Last-resort error dialog used when the main window itself failed to start."""
    try:
        MessageBox.error(None, title, message, detail=detail)
        return
    except Exception:  # noqa: BLE001 - fall through to the native fallback
        pass
    try:
        from PyQt6.QtWidgets import QMessageBox

        box = QMessageBox()
        box.setIcon(QMessageBox.Icon.Critical)
        box.setWindowTitle(title)
        box.setText(message)
        if detail:
            box.setDetailedText(detail)
        box.exec()
    except Exception:  # noqa: BLE001
        pass


__all__ = ["MessageBox", "show_fatal_error"]
