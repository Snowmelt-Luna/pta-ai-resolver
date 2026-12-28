"""Update-available dialog with release notes and official download action."""

from __future__ import annotations

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.core.updates import ReleaseInfo
from app.ui.theme.tokens import FONT_MONO, RADIUS_LG, palette, scrollbar_qss
from app.ui.widgets.components import FlatButton, style_label
from app.ui.widgets.glyphs import IconBadge


class UpdateDialog(QDialog):
    """Frameless dialog; ``choice`` is ``download``, ``skip`` or ``later``."""

    def __init__(
        self,
        parent: QWidget | None,
        info: ReleaseInfo,
        current_version: str,
    ) -> None:
        super().__init__(parent)
        self.info = info
        self.current_version = current_version
        self.choice = "later"
        self._positioned = False
        self._drag_offset: QPoint | None = None

        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(True)
        self.setWindowTitle("发现新版本")
        self.setFixedWidth(604)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 22, 22, 22)
        outer.setSpacing(0)

        self.panel = QFrame(self)
        self.panel.setObjectName("updatePanel")
        self.panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer.addWidget(self.panel)
        self._shadow = QGraphicsDropShadowEffect(self.panel)
        self._shadow.setBlurRadius(38)
        self._shadow.setOffset(0, 10)
        self.panel.setGraphicsEffect(self._shadow)

        body = QVBoxLayout(self.panel)
        body.setContentsMargins(22, 20, 22, 18)
        body.setSpacing(14)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(14)
        self.badge = IconBadge("spark", "accent", 42, radius=13, parent=self.panel)
        texts = QVBoxLayout()
        texts.setContentsMargins(0, 0, 0, 0)
        texts.setSpacing(5)
        self.title_label = QLabel(f"发现新版本 v{info.version}", self.panel)
        version_text = f"当前 v{current_version}  →  最新 v{info.version}"
        if info.published_at:
            version_text += f"  ·  发布于 {info.published_at[:10]}"
        self.version_label = QLabel(version_text, self.panel)
        self.version_label.setTextFormat(Qt.TextFormat.PlainText)
        texts.addWidget(self.title_label)
        texts.addWidget(self.version_label)
        header.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignTop)
        header.addLayout(texts, 1)
        body.addLayout(header)

        notes = info.notes.strip() or "该版本没有提供更新说明，可前往 Release 页面查看详情。"
        self.notes_edit = QPlainTextEdit(self.panel)
        self.notes_edit.setReadOnly(True)
        self.notes_edit.setPlainText(notes)
        self.notes_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.notes_edit.setMinimumHeight(190)
        self.notes_edit.setMaximumHeight(260)
        self.notes_edit.setFont(QFont(FONT_MONO, 9))
        body.addWidget(self.notes_edit)

        asset_text = ""
        if info.download_name:
            asset_text = f"安装包：{info.download_name}"
            if info.download_size:
                asset_text += f"（约 {info.download_size / 1048576:.1f} MB）"
        self.asset_label = QLabel(asset_text, self.panel)
        self.asset_label.setVisible(bool(asset_text))
        body.addWidget(self.asset_label)

        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 2, 0, 0)
        buttons.setSpacing(8)
        self.skip_button = FlatButton("跳过此版本", "ghost", self.panel, small=True)
        self.skip_button.clicked.connect(self._skip)
        self.later_button = FlatButton("稍后提醒", "secondary", self.panel)
        self.later_button.clicked.connect(self._later)
        self.download_button = FlatButton("前往下载", "primary", self.panel)
        self.download_button.setDefault(True)
        self.download_button.clicked.connect(self._download)
        buttons.addWidget(self.skip_button)
        buttons.addStretch(1)
        buttons.addWidget(self.later_button)
        buttons.addWidget(self.download_button)
        body.addLayout(buttons)

        self._apply_theme()
        self.download_button.setFocus(Qt.FocusReason.OtherFocusReason)

    def _apply_theme(self) -> None:
        pal = palette()
        self._shadow.setColor(QColor(0, 0, 0, 135 if pal.name == "dark" else 70))
        self.panel.setStyleSheet(
            f"QFrame#updatePanel {{ background: {pal.surface}; border: 1px solid {pal.border}; "
            f"border-radius: {RADIUS_LG + 4}px; }}"
        )
        style_label(self.title_label, color=pal.text, size=16, weight=700)
        style_label(self.version_label, color=pal.text_secondary, size=12)
        style_label(self.asset_label, color=pal.text_tertiary, size=11)
        self.notes_edit.setStyleSheet(
            f"QPlainTextEdit {{ background: {pal.code_bg}; color: {pal.text_secondary}; "
            f"border: 1px solid {pal.code_border}; border-radius: 8px; padding: 9px 11px; "
            f"font-family: '{FONT_MONO}', Consolas, monospace; font-size: 12px; "
            f"selection-background-color: {pal.selection}; }}" + scrollbar_qss()
        )
        self.badge.apply_theme()
        self.skip_button.apply_theme()
        self.later_button.apply_theme()
        self.download_button.apply_theme()

    def _download(self) -> None:
        self.choice = "download"
        self.accept()

    def _skip(self) -> None:
        self.choice = "skip"
        self.reject()

    def _later(self) -> None:
        self.choice = "later"
        self.reject()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self._later()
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

    def showEvent(self, event) -> None:  # noqa: N802
        if not self._positioned:
            self._positioned = True
            self.adjustSize()
            parent = self.parentWidget()
            if parent is not None:
                geo = parent.window().frameGeometry()
                self.move(geo.center().x() - self.width() // 2, geo.center().y() - self.height() // 2)
        super().showEvent(event)
