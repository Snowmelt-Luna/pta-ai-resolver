"""Global quick-command palette (Ctrl+Shift+P)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from PyQt6.QtCore import QEvent, QPoint, QSize, Qt, QTimer
from PyQt6.QtGui import QColor, QKeyEvent
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import LineEdit

from app.infra.errors import report_exception
from app.ui.theme.tokens import FONT_STACK, RADIUS_LG, palette, scrollbar_qss
from app.ui.widgets.components import style_label
from app.ui.widgets.glyphs import IconBadge


@dataclass(frozen=True)
class PaletteCommand:
    title: str
    hint: str
    keywords: str
    callback: Callable[[], None]


class CommandPalette(QDialog):
    """Compact launcher for navigation and common workspace actions."""

    def __init__(self, parent: QWidget | None, commands: list[PaletteCommand]) -> None:
        super().__init__(parent)
        self._commands = list(commands)
        self._filtered: list[PaletteCommand] = []
        self._positioned = False
        self._drag_offset: QPoint | None = None

        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setModal(True)
        self.setWindowTitle("快捷命令")
        self.setFixedWidth(620)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 22, 22, 22)
        outer.setSpacing(0)

        self.panel = QFrame(self)
        self.panel.setObjectName("commandPanel")
        self.panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        outer.addWidget(self.panel)
        self._shadow = QGraphicsDropShadowEffect(self.panel)
        self._shadow.setBlurRadius(38)
        self._shadow.setOffset(0, 10)
        self.panel.setGraphicsEffect(self._shadow)

        body = QVBoxLayout(self.panel)
        body.setContentsMargins(16, 14, 16, 12)
        body.setSpacing(10)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(10)
        self.badge = IconBadge("search", "accent", 30, radius=9, parent=self.panel)
        self.title_label = QLabel("快捷命令", self.panel)
        self.scope_label = QLabel("跳转页面、同步数据或快速执行常用操作", self.panel)
        header.addWidget(self.badge)
        header.addWidget(self.title_label)
        header.addWidget(self.scope_label)
        header.addStretch(1)
        body.addLayout(header)

        self.search_edit = LineEdit(self.panel)
        self.search_edit.setPlaceholderText("输入命令或关键词，例如：题库、同步、更新…")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setFixedHeight(38)
        self.search_edit.textChanged.connect(self._filter)
        self.search_edit.returnPressed.connect(self._activate_current)
        self.search_edit.installEventFilter(self)
        body.addWidget(self.search_edit)

        self.list = QListWidget(self.panel)
        self.list.setObjectName("commandList")
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setMinimumHeight(190)
        self.list.setMaximumHeight(330)
        self.list.itemClicked.connect(self._on_item_activated)
        self.list.itemActivated.connect(self._on_item_activated)
        body.addWidget(self.list)

        self.footer_label = QLabel(self.panel)
        self.footer_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        body.addWidget(self.footer_label)

        self._apply_theme()
        self._filter("")
        self.search_edit.setFocus(Qt.FocusReason.OtherFocusReason)

    # ------------------------------------------------------------------ theme
    def _apply_theme(self) -> None:
        pal = palette()
        self._shadow.setColor(QColor(0, 0, 0, 135 if pal.name == "dark" else 70))
        self.panel.setStyleSheet(
            f"QFrame#commandPanel {{ background: {pal.surface}; border: 1px solid {pal.border}; "
            f"border-radius: {RADIUS_LG + 4}px; }}"
        )
        style_label(self.title_label, color=pal.text, size=14, weight=700)
        style_label(self.scope_label, color=pal.text_tertiary, size=11)
        style_label(self.footer_label, color=pal.text_tertiary, size=11)
        self.search_edit.setStyleSheet(
            f"LineEdit {{ background: {pal.surface_alt}; color: {pal.text}; "
            f"border: 1px solid {pal.border}; border-radius: 8px; padding: 0 10px; "
            f"font-family: {FONT_STACK}; font-size: 13px; selection-background-color: {pal.selection}; }}"
            f"LineEdit:focus {{ border: 1px solid {pal.accent}; }}"
        )
        self.list.setStyleSheet(
            f"QListWidget#commandList {{ background: transparent; border: none; outline: none; "
            f"color: {pal.text}; font-family: {FONT_STACK}; font-size: 13px; padding: 0; }}"
            f"QListWidget#commandList::item {{ border-radius: 8px; padding: 6px 10px; margin: 1px 0; }}"
            f"QListWidget#commandList::item:hover {{ background: {pal.hover}; }}"
            f"QListWidget#commandList::item:selected {{ background: {pal.accent_soft}; color: {pal.text}; }}"
            + scrollbar_qss()
        )
        self.badge.apply_theme()

    # --------------------------------------------------------------- filtering
    def _filter(self, query: str) -> None:
        tokens = [part for part in (query or "").strip().lower().split() if part]
        self._filtered = []
        for command in self._commands:
            haystack = f"{command.title} {command.hint} {command.keywords}".lower()
            if all(token in haystack for token in tokens):
                self._filtered.append(command)

        self.list.clear()
        for index, command in enumerate(self._filtered):
            item = QListWidgetItem(f"{command.title}    ·  {command.hint}")
            item.setData(Qt.ItemDataRole.UserRole, index)
            item.setToolTip(command.hint)
            item.setSizeHint(QSize(0, 38))
            self.list.addItem(item)
        if self._filtered:
            self.list.setCurrentRow(0)
            self.footer_label.setText(
                f"{len(self._filtered)} 个命令 · ↑↓ 选择 · Enter 执行 · Esc 取消"
            )
        else:
            self.footer_label.setText("没有匹配的命令，换一个关键词试试")

    def _move_selection(self, delta: int) -> None:
        count = self.list.count()
        if count <= 0:
            return
        current = self.list.currentRow()
        if current < 0:
            current = 0 if delta >= 0 else count - 1
        else:
            current = (current + delta) % count
        self.list.setCurrentRow(current)
        item = self.list.item(current)
        if item is not None:
            self.list.scrollToItem(item)

    def _on_item_activated(self, item: QListWidgetItem) -> None:
        try:
            index = int(item.data(Qt.ItemDataRole.UserRole))
        except (TypeError, ValueError):
            return
        self._activate(index)

    def _activate_current(self) -> None:
        row = self.list.currentRow()
        if row < 0 and self.list.count():
            row = 0
        if row >= 0:
            self._activate(row)

    def _activate(self, index: int) -> None:
        if not (0 <= index < len(self._filtered)):
            return
        command = self._filtered[index]
        self.accept()
        QTimer.singleShot(0, lambda cmd=command: self._invoke(cmd))

    @staticmethod
    def _invoke(command: PaletteCommand) -> None:
        try:
            command.callback()
        except Exception as exc:  # noqa: BLE001 - keep the shell alive
            report_exception(exc, f"快捷命令：{command.title}")

    # ---------------------------------------------------------------- window
    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is self.search_edit and event.type() == QEvent.Type.KeyPress:
            key_event = event if isinstance(event, QKeyEvent) else None
            if key_event is not None:
                if key_event.key() == Qt.Key.Key_Down:
                    self._move_selection(1)
                    return True
                if key_event.key() == Qt.Key.Key_Up:
                    self._move_selection(-1)
                    return True
                if key_event.key() == Qt.Key.Key_Escape:
                    self.reject()
                    return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.reject()
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._activate_current()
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
                self.move(geo.center().x() - self.width() // 2, geo.top() + max(80, geo.height() // 5))
            self.search_edit.setFocus(Qt.FocusReason.OtherFocusReason)
        super().showEvent(event)
