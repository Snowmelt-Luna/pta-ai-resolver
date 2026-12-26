"""Frameless login dialog hosting the official PTA page in a QWebEngineView."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QCursor
from PyQt6.QtWidgets import QDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from app.ui.theme.native import apply_window_chrome
from app.ui.theme.tokens import palette
from app.ui.widgets.components import FlatButton, style_label


class _Header(QWidget):
    """Draggable header: title on the left, close button on the right."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedHeight(52)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 0, 10, 0)
        layout.setSpacing(10)
        self.title_label = QLabel("登录 PTA", self)
        self.hint_label = QLabel("在官方页面完成登录后会自动关闭本窗口", self)
        self.close_button = FlatButton("关闭", "ghost", self, small=True)
        layout.addWidget(self.title_label)
        layout.addWidget(self.hint_label)
        layout.addStretch(1)
        layout.addWidget(self.close_button)
        self.apply_theme()

    def apply_theme(self) -> None:
        pal = palette()
        self.setStyleSheet(f"_Header {{ background: {pal.surface}; border: none; }}")
        style_label(self.title_label, color=pal.text, size=14, weight=700)
        style_label(self.hint_label, color=pal.text_secondary, size=12)
        self.close_button.apply_theme()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self.window().windowHandle()
            if handle is not None:
                handle.startSystemMove()
                event.accept()
                return
        super().mousePressEvent(event)


class LoginDialog(QDialog):
    cancelled = pyqtSignal()

    def __init__(self, view, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._view = view
        self._closing_from_flow = False
        self.setWindowTitle("登录 PTA")
        self.setWindowFlags(
            Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint
        )
        self.resize(1000, 760)
        pal = palette()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(1, 1, 1, 1)
        layout.setSpacing(0)

        self.header = _Header(self)
        self.header.close_button.clicked.connect(self.reject)
        layout.addWidget(self.header)

        self._view.setParent(self)
        self._view.setStyleSheet("border: none;")
        layout.addWidget(self._view, 1)

        footer = QWidget(self)
        footer.setFixedHeight(44)
        footer.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        footer.setObjectName("loginFooter")
        footer.setStyleSheet(f"QWidget#loginFooter {{ background: {pal.surface_alt}; border-top: 1px solid {pal.border}; }}")
        footer_layout = QHBoxLayout(footer)
        footer_layout.setContentsMargins(18, 0, 18, 0)
        self.footer_label = QLabel("支持账号密码、短信验证码、微信扫码等官方登录方式", footer)
        style_label(self.footer_label, color=pal.text_tertiary, size=12)
        self.cancel_button = FlatButton("取消", "secondary", footer, small=True)
        self.cancel_button.setFixedHeight(28)
        self.cancel_button.clicked.connect(self.reject)
        footer_layout.addWidget(self.footer_label)
        footer_layout.addStretch(1)
        footer_layout.addWidget(self.cancel_button)
        layout.addWidget(footer)

        self.setStyleSheet(
            f"LoginDialog {{ background: {pal.surface}; border: 1px solid {pal.border}; }}"
        )

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        apply_window_chrome(self, dark=(palette().name == "dark"))

    # Called by the login flow once the session is valid: must not emit ``cancelled``.
    def close_by_flow(self) -> None:
        self._closing_from_flow = True
        self.close()

    def reject(self) -> None:  # noqa: D401 - Esc key and close actions
        if not self._closing_from_flow:
            self._closing_from_flow = True
            self.cancelled.emit()
        self.close()

    def closeEvent(self, event) -> None:  # noqa: N802
        if not self._closing_from_flow:
            self._closing_from_flow = True
            self.cancelled.emit()
        super().closeEvent(event)
