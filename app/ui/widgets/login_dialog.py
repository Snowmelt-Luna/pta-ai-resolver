"""Fluent-style standalone login dialog hosting the official PTA login page."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from qfluentwidgets import BodyLabel, FluentIcon as FIF, PushButton, TitleLabel
from PyQt6.QtWebEngineWidgets import QWebEngineView


class LoginDialog(QWidget):
    cancelled = pyqtSignal()

    def __init__(self, web_view: QWebEngineView, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("登录 PTA · PTA AI Resolver")
        self.resize(1040, 720)
        self.setMinimumSize(820, 560)
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.WindowCloseButtonHint)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(12)
        title = TitleLabel("登录拼题 A", self)
        hint = BodyLabel("请在下方官方页面完成登录（含验证码），完成后本窗口将自动关闭。", self)
        header.addWidget(title)
        header.addWidget(hint, 1)
        layout.addLayout(header)

        web_view.setMinimumHeight(400)
        layout.addWidget(web_view, 1)

        footer = QHBoxLayout()
        footer.addStretch(1)
        self.cancel_button = PushButton("取消", self)
        self.cancel_button.setIcon(FIF.CLOSE)
        self.cancel_button.setFixedWidth(110)
        self.cancel_button.clicked.connect(self._on_cancel)
        footer.addWidget(self.cancel_button)
        layout.addLayout(footer)

        self._closing_by_flow = False

    def close_by_flow(self) -> None:
        self._closing_by_flow = True
        self.close()

    def _on_cancel(self) -> None:
        self.cancelled.emit()
        self.close_by_flow()

    def closeEvent(self, event) -> None:  # type: ignore[override]
        if not self._closing_by_flow:
            self.cancelled.emit()
            self._closing_by_flow = True
        super().closeEvent(event)
