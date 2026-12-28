"""主窗口：无边框外壳 + 顶部横栏（品牌 / 页签 / 同步状态 / 账号 / 窗口控制）。"""

from __future__ import annotations

from datetime import datetime, timedelta

from PyQt6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QCursor, QDesktopServices, QKeySequence, QPainter, QPen, QShortcut
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app import __version__
from app.core.coordinator import TaskCoordinator
from app.core.events import bus
from app.core.pta.client import PtaClient
from app.core.pta.login import LoginFlow
from app.core.pta.runner import PtaRunner
from app.core.pta.session import SessionKeeper
from app.core.sync_worker import SyncWorker
from app.core.tasks import run_async
from app.core.updates import RELEASES_PAGE_URL, ReleaseInfo, fetch_latest_release
from app.infra.config import Settings, load_settings, save_settings
from app.infra.logger import logger
from app.ui.interface.records import RecordsPage
from app.ui.interface.settings import SettingsPage
from app.ui.interface.solver import SolverPage
from app.ui.interface.workbench import WorkbenchPage
from app.ui.theme.native import apply_window_chrome
from app.ui.theme.theme_manager import ThemeManager, theme_signals
from app.ui.theme.tokens import palette
from app.ui.widgets.command_palette import CommandPalette, PaletteCommand
from app.ui.widgets.components import refresh_children, style_label
from app.ui.widgets.message_box import MessageBox
from app.ui.widgets.onboarding import OnboardingDialog
from app.ui.widgets.toast import toast
from app.ui.widgets.update_dialog import UpdateDialog
from app.ui.window_geometry import (
    DEFAULT_WINDOW_HEIGHT,
    DEFAULT_WINDOW_WIDTH,
    MIN_WINDOW_HEIGHT,
    MIN_WINDOW_WIDTH,
    centered_position,
    default_window_size,
)

_NAV_ITEMS = (("workbench", "工作台"), ("solver", "题库"), ("records", "记录"), ("settings", "设置"))


class NavTab(QPushButton):
    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setCheckable(True)
        self.setFixedHeight(56)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.apply_theme()

    def apply_theme(self) -> None:
        pal = palette()
        self.setStyleSheet(
            f"NavTab {{ background: transparent; border: none; border-bottom: 2px solid transparent; "
            f"padding: 0 14px; font-size: 13px; font-weight: 500; color: {pal.text_secondary}; "
            "outline: none; }"
            f"NavTab:hover {{ color: {pal.text}; }}"
            f"NavTab:checked {{ color: {pal.text}; font-weight: 700; "
            f"border-bottom: 2px solid {pal.accent}; }}"
        )


class WindowButton(QWidget):
    """Custom-painted caption button (minimise / maximise / restore / close)."""

    clicked = pyqtSignal()

    def __init__(self, kind: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.kind = kind
        self._hover = False
        self._suppress_release = False
        self.setFixedSize(36, 30)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setToolTip({"min": "最小化", "max": "最大化", "restore": "向下还原", "close": "关闭"}.get(kind, ""))

    def set_kind(self, kind: str) -> None:
        if kind != self.kind:
            self.kind = kind
            self.update()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        # Accept the press here: an ignored press bubbles up to TopBar, which
        # starts a native window-move loop that swallows the release (so a
        # single click was lost and only a double click seemed to work).
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self._suppress_release = False
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._suppress_release = True
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            if self._suppress_release:
                self._suppress_release = False
                event.accept()
                return
            self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        pal = palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self._hover:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(pal.danger if self.kind == "close" else pal.hover))
            painter.drawRoundedRect(QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0), 6, 6)
        color = QColor("#FFFFFF" if (self.kind == "close" and self._hover) else (pal.text if self._hover else pal.text_secondary))
        pen = QPen(color, 1.3)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        if self.kind == "min":
            painter.drawLine(QPointF(cx - 5.0, cy), QPointF(cx + 5.0, cy))
        elif self.kind == "max":
            painter.drawRoundedRect(QRectF(cx - 5.0, cy - 5.0, 10.0, 10.0), 1.5, 1.5)
        elif self.kind == "restore":
            painter.drawRoundedRect(QRectF(cx - 5.5, cy - 2.0, 7.5, 7.5), 1.5, 1.5)
            painter.drawLine(QPointF(cx - 2.5, cy - 4.5), QPointF(cx + 4.0, cy - 4.5))
            painter.drawLine(QPointF(cx + 4.5, cy - 4.0), QPointF(cx + 4.5, cy + 2.5))
        else:
            painter.drawLine(QPointF(cx - 5.0, cy - 5.0), QPointF(cx + 5.0, cy + 5.0))
            painter.drawLine(QPointF(cx + 5.0, cy - 5.0), QPointF(cx - 5.0, cy + 5.0))
        painter.end()


class AccountButton(QWidget):
    clicked = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._hover = False
        self._suppress_release = False
        self.setFixedHeight(32)
        self.setMinimumWidth(120)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 0, 12, 0)
        layout.setSpacing(7)
        self.avatar = QLabel("我", self)
        self.avatar.setFixedSize(24, 24)
        self.avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.name_label = QLabel("未登录", self)
        layout.addWidget(self.avatar)
        layout.addWidget(self.name_label)

    def set_name(self, name: str, logged_in: bool) -> None:
        display = name or ("已登录" if logged_in else "未登录")
        self.name_label.setText(display)
        self.avatar.setText((display[:1] if logged_in else "我") or "我")

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self._suppress_release = False
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._suppress_release = True
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            if self._suppress_release:
                self._suppress_release = False
                event.accept()
                return
            self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def apply_theme(self) -> None:
        pal = palette()
        self.setStyleSheet(
            f"AccountButton {{ background: {'transparent'}; border: none; }}"
        )
        self.avatar.setStyleSheet(
            f"QLabel {{ background: {pal.accent_soft}; color: {pal.accent}; border-radius: 12px; "
            "font-size: 11px; font-weight: 700; }"
        )
        style_label(self.name_label, color=pal.text, size=12)
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        pal = palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor(pal.border), 1.0)
        painter.setPen(pen)
        painter.setBrush(QColor(pal.hover if self._hover else pal.surface))
        painter.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0), 16, 16)
        painter.end()


class ThemeToggle(QWidget):
    """Half-filled circle that toggles light/dark (crisp at any DPI)."""

    clicked = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._hover = False
        self._suppress_release = False
        self.setFixedSize(34, 32)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setToolTip("切换浅色 / 深色")

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self._suppress_release = False
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._suppress_release = True
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            if self._suppress_release:
                self._suppress_release = False
                event.accept()
                return
            self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        pal = palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if self._hover:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(pal.hover))
            painter.drawRoundedRect(QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0), 8, 8)
        color = QColor(pal.text if self._hover else pal.text_secondary)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        circle = QRectF(cx - 6.5, cy - 6.5, 13.0, 13.0)
        painter.setPen(QPen(color, 1.3))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(circle)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawPie(circle, 90 * 16, 180 * 16)
        painter.end()


class SyncPill(QFrame):
    """Clickable sync-status capsule (accepts its own press so TopBar does not drag)."""

    clicked = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._suppress_release = False
        self.setObjectName("syncPill")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self._suppress_release = False
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._suppress_release = True
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            if self._suppress_release:
                self._suppress_release = False
                event.accept()
                return
            self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class TopBar(QWidget):
    page_selected = pyqtSignal(str)
    theme_toggled = pyqtSignal()
    sync_clicked = pyqtSignal()
    account_sync = pyqtSignal()
    account_logout = pyqtSignal()
    account_login = pyqtSignal()
    retry_failed_requested = pyqtSignal()
    update_requested = pyqtSignal()
    palette_requested = pyqtSignal()
    help_requested = pyqtSignal()
    minimize_requested = pyqtSignal()
    maximize_requested = pyqtSignal()
    close_requested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("topBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(56)
        self._logged_in = False
        self._failed_count = 0
        self._update_version = ""

        layout = QHBoxLayout(self)
        layout.setContentsMargins(20, 0, 8, 0)
        layout.setSpacing(0)

        brand = QWidget(self)
        brand_layout = QHBoxLayout(brand)
        brand_layout.setContentsMargins(0, 0, 0, 0)
        brand_layout.setSpacing(9)
        self.logo = QLabel("</>", brand)
        self.logo.setFixedSize(28, 28)
        self.logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.brand_name = QLabel("PTA AI Resolver", brand)
        self.brand_ver = QLabel(f"v{__version__}", brand)
        brand_layout.addWidget(self.logo)
        brand_layout.addWidget(self.brand_name)
        brand_layout.addWidget(self.brand_ver)
        layout.addWidget(brand)
        layout.addSpacing(22)

        self.tabs: dict[str, NavTab] = {}
        tabs_layout = QHBoxLayout()
        tabs_layout.setContentsMargins(0, 0, 0, 0)
        tabs_layout.setSpacing(2)
        for key, text in _NAV_ITEMS:
            tab = NavTab(text, self)
            tab.clicked.connect(lambda _=False, k=key: self.page_selected.emit(k))
            tabs_layout.addWidget(tab)
            self.tabs[key] = tab
        layout.addLayout(tabs_layout)
        layout.addStretch(1)

        self.sync_pill = SyncPill(self)
        sync_layout = QHBoxLayout(self.sync_pill)
        sync_layout.setContentsMargins(10, 0, 10, 0)
        sync_layout.setSpacing(5)
        self.sync_dot = QLabel("●", self.sync_pill)
        self.sync_text = QLabel("未登录", self.sync_pill)
        sync_layout.addWidget(self.sync_dot)
        sync_layout.addWidget(self.sync_text)
        self.sync_pill.clicked.connect(self.sync_clicked.emit)
        layout.addWidget(self.sync_pill)
        layout.addSpacing(10)

        self.account = AccountButton(self)
        self.account.clicked.connect(self._open_account_menu)
        layout.addWidget(self.account)
        layout.addSpacing(8)

        self.theme_button = ThemeToggle(self)
        self.theme_button.clicked.connect(self.theme_toggled.emit)
        layout.addWidget(self.theme_button)
        layout.addSpacing(8)

        for kind, signal, tip in (
            ("min", self.minimize_requested, "最小化"),
            ("max", self.maximize_requested, "最大化"),
            ("close", self.close_requested, "关闭"),
        ):
            button = WindowButton(kind, self)
            button.setToolTip(tip)
            button.clicked.connect(signal.emit)
            if kind == "max":
                self.max_button = button
            layout.addWidget(button)

    # ------------------------------------------------------------- behaviour
    def _open_account_menu(self) -> None:
        pal = palette()
        menu = QMenu(self)
        menu.setStyleSheet(
            f"QMenu {{ background: {pal.surface}; color: {pal.text}; border: 1px solid {pal.border}; "
            "border-radius: 8px; padding: 6px; }"
            f"QMenu::item {{ padding: 6px 18px; border-radius: 5px; font-size: 12px; }}"
            f"QMenu::item:selected {{ background: {pal.hover}; }}"
            f"QMenu::separator {{ height: 1px; background: {pal.border}; margin: 5px 8px; }}"
        )
        if self._logged_in:
            menu.addAction("同步官方数据", self.account_sync.emit)
            if self._failed_count > 0:
                menu.addAction(f"重试失败题集（{self._failed_count}）", self.retry_failed_requested.emit)
            menu.addAction(
                f"发现新版本 v{self._update_version}" if self._update_version else "检查更新",
                self.update_requested.emit,
            )
            menu.addAction("快捷命令 · Ctrl+Shift+P", self.palette_requested.emit)
            menu.addAction("新手引导", self.help_requested.emit)
            menu.addSeparator()
            menu.addAction("退出登录", self.account_logout.emit)
        else:
            menu.addAction("登录 PTA", self.account_login.emit)
            menu.addAction("同步官方数据", self.account_sync.emit)
            if self._failed_count > 0:
                menu.addAction(f"重试失败题集（{self._failed_count}）", self.retry_failed_requested.emit)
            menu.addAction(
                f"发现新版本 v{self._update_version}" if self._update_version else "检查更新",
                self.update_requested.emit,
            )
            menu.addAction("快捷命令 · Ctrl+Shift+P", self.palette_requested.emit)
            menu.addAction("新手引导", self.help_requested.emit)
        menu.exec(self.account.mapToGlobal(QPoint(0, self.account.height() + 4)))

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self.window().windowHandle()
            if handle is not None:
                handle.startSystemMove()
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.maximize_requested.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    # ------------------------------------------------------------------ state
    def set_active(self, key: str) -> None:
        for name, tab in self.tabs.items():
            tab.setChecked(name == key)

    def set_maximized(self, maximized: bool) -> None:
        self.max_button.set_kind("restore" if maximized else "max")

    def set_logged_in(self, logged_in: bool, name: str = "") -> None:
        self._logged_in = logged_in
        self.account.set_name(name, logged_in)
        if not logged_in:
            self.set_status("未登录")
        self.account.apply_theme()

    def set_user_name(self, name: str) -> None:
        self.account.set_name(name, self._logged_in)
        self.account.apply_theme()

    def set_failed_sets(self, count: int) -> None:
        self._failed_count = max(0, int(count))

    def set_update_available(self, version: str) -> None:
        self._update_version = (version or "").strip()

    def set_status(self, message: str, kind: str | None = None) -> None:
        pal = palette()
        text = (message or "").strip()
        if len(text) > 26:
            text = text[:25] + "…"
        if kind is None:
            if "未登录" in message:
                kind = "off"
            elif "失败" in message or "错误" in message:
                kind = "warn"
            elif "同步" in message or "正在" in message or "开始" in message:
                kind = "busy"
            else:
                kind = "ok"
        color = {
            "ok": pal.success,
            "busy": pal.accent,
            "warn": pal.warning,
            "off": pal.text_tertiary,
        }.get(kind, pal.success)
        self.sync_text.setText(text or "就绪")
        self.sync_dot.setStyleSheet(f"color: {color}; font-size: 10px; background: transparent;")
        style_label(self.sync_text, color=pal.text_secondary, size=12)
        self.sync_pill.setToolTip(message or "")

    # ------------------------------------------------------------------ theme
    def apply_theme(self) -> None:
        pal = palette()
        self.setStyleSheet(
            f"QWidget#topBar {{ background: {pal.surface}; border: none; "
            f"border-bottom: 1px solid {pal.border}; }}"
            f"QFrame#syncPill {{ background: {pal.surface_alt}; border: 1px solid {pal.border}; "
            "border-radius: 14px; }"
        )
        self.logo.setStyleSheet(
            f"QLabel {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1, "
            f"stop:0 {pal.accent}, stop:1 #0EA5E9); color: #FFFFFF; border-radius: 8px; "
            "font-size: 11px; font-weight: 800; }}"
        )
        style_label(self.brand_name, color=pal.text, size=14, weight=700)
        style_label(self.brand_ver, color=pal.text_tertiary, size=10)
        for tab in self.tabs.values():
            tab.apply_theme()
        style_label(self.sync_text, color=pal.text_secondary, size=12)
        self.account.apply_theme()
        refresh_children(self)
        for widget in (self.sync_pill, self.account, self.max_button, self.logo, self.theme_button):
            widget.update()


class _ResizeGrip(QWidget):
    def __init__(self, parent: QWidget, edges: Qt.Edge, cursor: Qt.CursorShape) -> None:
        super().__init__(parent)
        self._edges = edges
        self.setCursor(QCursor(cursor))
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self.window().windowHandle()
            if handle is not None:
                handle.startSystemResize(self._edges)
                event.accept()
                return
        super().mousePressEvent(event)


class MainWindow(QMainWindow):
    def __init__(self, settings: Settings | None = None) -> None:
        super().__init__()
        self.settings = settings or load_settings()
        ThemeManager.apply(self.settings.theme)

        self.user_name = ""
        self._sync_thread: SyncWorker | None = None
        self._login_started = False
        self._onboarding_dialog: OnboardingDialog | None = None
        self._error_dialog_open = False
        self._sync_failed_sets: list[str] = []
        self._latest_release: ReleaseInfo | None = None
        self._checking_update = False
        self._palette: CommandPalette | None = None

        self.session = SessionKeeper(self.settings)
        self.login_flow = LoginFlow(self.settings, self.session, self)
        self.pta_client = PtaClient(self.session)
        self.runner = PtaRunner(
            self.pta_client,
            poll_interval=self.settings.solver.debug_poll_interval,
            debug_timeout=self.settings.solver.debug_timeout_sec,
            submit_interval=self.settings.pta.submit_interval_sec,
        )
        self.coordinator = TaskCoordinator(self.settings, self.session, self)

        self.setWindowTitle("PTA AI Resolver")
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
        self._apply_default_geometry()

        self._root = QWidget(self)
        self._root.setObjectName("root")
        self._root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        root_layout = QVBoxLayout(self._root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        self.topbar = TopBar(self._root)
        root_layout.addWidget(self.topbar)
        self.stack = QStackedWidget(self._root)
        root_layout.addWidget(self.stack, 1)
        self.setCentralWidget(self._root)

        self.workbench = WorkbenchPage(self.coordinator, self)
        self.solver = SolverPage(self.settings, self.coordinator, self.runner, self.pta_client, self)
        self.records = RecordsPage(self)
        self.settings_page = SettingsPage(self)
        self._pages: dict[str, QWidget] = {
            "workbench": self.workbench,
            "solver": self.solver,
            "records": self.records,
            "settings": self.settings_page,
        }
        for key, _ in _NAV_ITEMS:
            self.stack.addWidget(self._pages[key])
        self._current_page = "workbench"
        self.topbar.set_active("workbench")

        self._make_grips()
        self._wire()
        self._command_shortcut = QShortcut(QKeySequence("Ctrl+Shift+P"), self)
        self._command_shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
        self._command_shortcut.activated.connect(self.open_command_palette)
        self._apply_theme()
        QTimer.singleShot(0, self._startup)
        QTimer.singleShot(0, self._layout_grips)

    def _apply_default_geometry(self) -> None:
        """Default window = 1920x1080 device pixels (logical size follows the screen DPR)."""
        screen = QApplication.primaryScreen()
        if screen is None:
            self.setMinimumSize(MIN_WINDOW_WIDTH, MIN_WINDOW_HEIGHT)
            self.resize(DEFAULT_WINDOW_WIDTH, DEFAULT_WINDOW_HEIGHT)
            return
        available = screen.availableGeometry()
        width, height = default_window_size(
            available.width(), available.height(), screen.devicePixelRatio()
        )
        # Never let the minimum-size constraint override the 1920x1080 default on
        # high-DPI screens where the logical size is smaller.
        self.setMinimumSize(min(MIN_WINDOW_WIDTH, width), min(MIN_WINDOW_HEIGHT, height))
        self.resize(width, height)
        x, y = centered_position(
            available.x(), available.y(), available.width(), available.height(), width, height
        )
        self.move(x, y)

    # ------------------------------------------------------------------ grips
    def _make_grips(self) -> None:
        edge = Qt.Edge
        shape = Qt.CursorShape
        self._grip_tl = _ResizeGrip(self._root, edge.LeftEdge | edge.TopEdge, shape.SizeFDiagCursor)
        self._grip_tr = _ResizeGrip(self._root, edge.RightEdge | edge.TopEdge, shape.SizeBDiagCursor)
        self._grip_bl = _ResizeGrip(self._root, edge.LeftEdge | edge.BottomEdge, shape.SizeBDiagCursor)
        self._grip_br = _ResizeGrip(self._root, edge.RightEdge | edge.BottomEdge, shape.SizeFDiagCursor)
        self._grip_l = _ResizeGrip(self._root, edge.LeftEdge, shape.SizeHorCursor)
        self._grip_r = _ResizeGrip(self._root, edge.RightEdge, shape.SizeHorCursor)
        self._grip_t = _ResizeGrip(self._root, edge.TopEdge, shape.SizeVerCursor)
        self._grip_b = _ResizeGrip(self._root, edge.BottomEdge, shape.SizeVerCursor)
        self._grips = [
            self._grip_tl, self._grip_tr, self._grip_bl, self._grip_br,
            self._grip_l, self._grip_r, self._grip_t, self._grip_b,
        ]

    def _layout_grips(self) -> None:
        if self.isMaximized() or self.isFullScreen():
            for grip in self._grips:
                grip.hide()
            return
        width, height, thickness = self.width(), self.height(), 5
        self._grip_tl.setGeometry(0, 0, thickness, thickness)
        self._grip_tr.setGeometry(width - thickness, 0, thickness, thickness)
        self._grip_bl.setGeometry(0, height - thickness, thickness, thickness)
        self._grip_br.setGeometry(width - thickness, height - thickness, thickness, thickness)
        self._grip_l.setGeometry(0, thickness, thickness, height - 2 * thickness)
        self._grip_r.setGeometry(width - thickness, thickness, thickness, height - 2 * thickness)
        self._grip_t.setGeometry(thickness, 0, width - 2 * thickness, thickness)
        self._grip_b.setGeometry(thickness, height - thickness, width - 2 * thickness, thickness)
        for grip in self._grips:
            grip.raise_()
            grip.show()

    # ------------------------------------------------------------------ wiring
    def _wire(self) -> None:
        self.topbar.page_selected.connect(self.navigate)
        self.topbar.theme_toggled.connect(self._toggle_theme)
        self.topbar.sync_clicked.connect(self._on_sync_clicked)
        self.topbar.account_sync.connect(self._on_sync_clicked)
        self.topbar.retry_failed_requested.connect(self._retry_failed_sets)
        self.topbar.update_requested.connect(lambda: self.check_updates(manual=True))
        self.topbar.palette_requested.connect(self.open_command_palette)
        self.topbar.account_login.connect(self._start_login)
        self.topbar.account_logout.connect(self.request_logout)
        self.topbar.help_requested.connect(self.show_onboarding)
        self.topbar.minimize_requested.connect(self.showMinimized)
        self.topbar.maximize_requested.connect(self._toggle_maximize)
        self.topbar.close_requested.connect(self.close)

        bus.status_changed.connect(self.topbar.set_status)
        bus.error_occurred.connect(lambda msg: self._toast("error", "出错了", msg))
        bus.logout_requested.connect(self.request_logout)

        self.login_flow.succeeded.connect(self._on_login_succeeded)
        self.login_flow.cancelled.connect(self._on_login_cancelled)
        self.login_flow.failed.connect(lambda msg: self._toast("error", "登录失败", msg))
        theme_signals.changed.connect(self._on_theme_changed)

    # ---------------------------------------------------------------- chrome
    def _style_root(self) -> None:
        pal = palette()
        border = "none" if self.isMaximized() else f"1px solid {pal.border}"
        self._root.setStyleSheet(f"QWidget#root {{ background: {pal.bg}; border: {border}; }}")

    def _apply_theme(self) -> None:
        pal = palette()
        self._style_root()
        self.topbar.apply_theme()
        apply_window_chrome(self, dark=(pal.name == "dark"))

    def _on_theme_changed(self, _mode: str) -> None:
        self._apply_theme()

    def _toggle_theme(self) -> None:
        target = "LIGHT" if ThemeManager.is_dark() else "DARK"
        self.settings.theme = target
        try:
            save_settings(self.settings)
        except OSError as exc:
            logger.warning("保存主题失败: %s", exc)
        ThemeManager.apply(target)
        if hasattr(self, "settings_page"):
            self.settings_page.theme_seg.set_current(target, emit=False)

    def _toggle_maximize(self) -> None:
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    # ------------------------------------------------------------- navigation
    def navigate(self, key: str) -> None:
        page = self._pages.get(key)
        if page is None:
            return
        self.stack.setCurrentWidget(page)
        self._current_page = key
        self.topbar.set_active(key)

    def open_problem_set(self, set_id: str, problem_id: str = "") -> None:
        self.navigate("solver")
        self.solver.open_set(set_id, problem_id)

    # ---------------------------------------------------- onboarding / startup
    def _startup(self) -> None:
        if not self.settings.onboarding_done:
            self.show_onboarding(then=self._after_startup)
            return
        self._after_startup()

    def _after_startup(self) -> None:
        self._bootstrap()
        QTimer.singleShot(2500, self._auto_check_updates)

    def show_onboarding(self, then=None) -> None:
        """Show the onboarding tour (modal overlay) and persist that it was seen."""
        if self._onboarding_dialog is not None:
            return
        dialog = OnboardingDialog(self, version=__version__)
        self._onboarding_dialog = dialog
        try:
            dialog.exec()
        finally:
            self._onboarding_dialog = None
            self._mark_onboarding_done()
        if callable(then):
            QTimer.singleShot(0, then)

    def _mark_onboarding_done(self) -> None:
        if self.settings.onboarding_done:
            return
        self.settings.onboarding_done = True
        try:
            save_settings(self.settings)
        except OSError as exc:
            logger.warning("保存新手引导状态失败: %s", exc)

    # --------------------------------------------------------------- session
    def _bootstrap(self) -> None:
        if not self.session.load_from_store():
            self._start_login()
            return
        run_async(self.session.is_ready, self._on_session_checked, self._on_session_error)

    def _on_session_checked(self, ok: bool) -> None:
        if ok:
            bus.session_changed.emit(True)
            self.topbar.set_logged_in(True)
            self._fetch_user_name()
            self.start_sync("auto")
        else:
            self._start_login()

    def _on_session_error(self, _message: str) -> None:
        self._start_login()

    def _start_login(self) -> None:
        if self._login_started:
            return
        self._login_started = True
        self.topbar.set_logged_in(False)
        self.topbar.set_status("未登录 · 请完成 PTA 登录")
        QTimer.singleShot(160, self.login_flow.start)

    def _on_login_succeeded(self, _cookies) -> None:
        self._login_started = False
        bus.session_changed.emit(True)
        self.topbar.set_logged_in(True)
        self.topbar.set_status("登录成功 · 正在同步…")
        self._fetch_user_name()
        self.start_sync("auto")

    def _on_login_cancelled(self) -> None:
        self._login_started = False
        self.topbar.set_logged_in(False)
        self.topbar.set_status("未登录 · 可离线浏览本地缓存")

    def _fetch_user_name(self) -> None:
        def job():
            return self.pta_client.current_user()

        def done(payload) -> None:
            if not isinstance(payload, dict):
                return
            data = payload.get("user") if isinstance(payload.get("user"), dict) else payload
            name = str(data.get("nickname") or data.get("username") or data.get("email") or "")
            self.user_name = name
            if name:
                self.topbar.set_user_name(name)
            self.settings_page._update_account()

        run_async(job, done, lambda _message: None)

    def request_logout(self) -> None:
        running = self.coordinator.queue.active()
        if not MessageBox.confirm(
            self,
            "退出登录",
            "退出后需要重新登录 PTA 才能继续同步题库与提交记录。"
            + ("\n\n当前有任务正在运行，退出登录会取消它们，且不会继续自动提交。" if running else ""),
            confirm_text="退出登录",
            cancel_text="取消",
            danger=True,
        ):
            return
        self.logout()

    def logout(self) -> None:
        self.coordinator.cancel_all()
        if self._sync_thread is not None and self._sync_thread.isRunning():
            self._sync_thread.requestInterruption()
        self.session.clear()
        bus.session_changed.emit(False)
        self.topbar.set_logged_in(False)
        self.topbar.set_status("已退出登录")
        self._login_started = False
        QTimer.singleShot(140, self._start_login)

    # ------------------------------------------------------------------- sync
    def _on_sync_clicked(self) -> None:
        if not self.session.cookie_records:
            self._start_login()
            return
        self.start_sync("auto")

    def start_sync(self, mode: str = "auto", only_set_ids: list[str] | None = None) -> None:
        if self._sync_thread is not None and self._sync_thread.isRunning():
            self.topbar.set_status("正在同步中，请稍候…")
            return
        if not self.session.cookie_records:
            self.topbar.set_status("未登录")
            return
        self._sync_thread = SyncWorker(
            self.settings, self.session.cookie_records, mode, self,
            only_set_ids=only_set_ids,
        )
        self._sync_thread.progressed.connect(self.topbar.set_status)
        self._sync_thread.synced.connect(self._on_sync_done)
        self._sync_thread.failed.connect(self._on_sync_failed)
        self.topbar.set_status("正在同步 PTA 数据…")
        self._sync_thread.start()

    def _retry_failed_sets(self) -> None:
        if not self._sync_failed_sets:
            return
        self.start_sync("auto", only_set_ids=list(self._sync_failed_sets))
        self.topbar.set_status(f"正在重试 {len(self._sync_failed_sets)} 个失败题集…")

    def _on_sync_done(self, report) -> None:
        failed = getattr(report, "failed_sets", None) or []
        self._sync_failed_sets = sorted({str(item.get("id") or "") for item in failed if item.get("id")})
        self.topbar.set_failed_sets(len(self._sync_failed_sets))
        logger.info(
            "同步完成：%s 个题目集，%s 道题，%s 条提交，%s 项失败",
            getattr(report, "sets", 0), getattr(report, "problems", 0),
            getattr(report, "submissions", 0), len(failed),
        )
        bus.problem_sets_loaded.emit([])
        bus.progress_changed.emit()
        parts = [f"已同步 · {getattr(report, 'sets', 0)} 个题目集"]
        if getattr(report, "problems", 0):
            parts.append(f"{report.problems} 道题")
        if failed:
            parts.append(f"{len(failed)} 项失败")
            detail = "\n".join(f"· {item.get('title')} {item.get('stage')}: {item.get('reason')}" for item in failed[:8])
            self.topbar.sync_pill.setToolTip(f"同步失败题集：\n{detail}")
            self._toast("warning", "部分题集同步失败", f"{len(failed)} 项失败，可在账号菜单点「重试失败题集」")
        self.topbar.set_status(" · ".join(parts), "warn" if failed else "ok")

    def _on_sync_failed(self, message: str) -> None:
        logger.warning("同步失败: %s", message)
        self.topbar.set_status(f"同步失败：{message}", "warn")
        self._toast("warning", "同步失败", message)

    # ----------------------------------------------------------------- updates
    def _auto_check_updates(self) -> None:
        prefs = self.settings.updates
        if not prefs.auto_check or self._checking_update:
            return
        if prefs.last_checked_at:
            try:
                elapsed = datetime.now() - datetime.fromisoformat(prefs.last_checked_at)
                if elapsed < timedelta(hours=24):
                    return
            except ValueError:
                pass
        self.check_updates(manual=False)

    def check_updates(self, manual: bool = True) -> None:
        if self._checking_update:
            if manual:
                self._toast("info", "正在检查更新", "请稍候，更新服务响应后会自动提示")
            return
        self._checking_update = True
        if manual:
            self.topbar.set_status("正在检查更新…", "busy")
        run_async(
            lambda: fetch_latest_release(__version__),
            lambda info: self._on_update_checked(info, manual),
            lambda message: self._on_update_error(message, manual),
        )

    def _on_update_checked(self, info: ReleaseInfo, manual: bool) -> None:
        self._checking_update = False
        self.settings.updates.last_checked_at = datetime.now().isoformat(timespec="seconds")
        try:
            save_settings(self.settings)
        except OSError as exc:
            logger.warning("保存更新检查时间失败: %s", exc)
        self._latest_release = info if info.has_update else None
        self.topbar.set_update_available(info.version if info.has_update else "")
        if hasattr(self, "settings_page"):
            self.settings_page.set_update_state(info)
        if info.has_update:
            logger.info("发现新版本 v%s（当前 v%s）", info.version, __version__)
            if not manual and self.settings.updates.skipped_version == info.version:
                return
            self._show_update_dialog(info)
            return
        if manual:
            self.topbar.set_status("已是最新版本", "ok")
            self._toast("success", "已是最新版本", f"当前 v{__version__} 已是最新")

    def _on_update_error(self, message: str, manual: bool) -> None:
        self._checking_update = False
        logger.warning("检查更新失败: %s", message)
        if manual:
            self.topbar.set_status("检查更新失败", "warn")
            self._toast("warning", "检查更新失败", message)

    def _show_update_dialog(self, info: ReleaseInfo) -> None:
        dialog = UpdateDialog(self, info, __version__)
        try:
            dialog.exec()
            choice = dialog.choice
        finally:
            dialog.deleteLater()
        if choice == "download":
            QDesktopServices.openUrl(QUrl(info.html_url or RELEASES_PAGE_URL))
        elif choice == "skip":
            self.settings.updates.skipped_version = info.version
            try:
                save_settings(self.settings)
            except OSError as exc:
                logger.warning("保存跳过版本失败: %s", exc)
            self._toast("info", "已跳过此版本", f"v{info.version} 不再主动提醒，仍可在设置中手动检查")

    # ----------------------------------------------------------- command palette
    def _palette_commands(self) -> list[PaletteCommand]:
        return [
            PaletteCommand("打开工作台", "查看学习进度、最近提交与运行队列", "workbench home 工作台 首页",
                           lambda: self.navigate("workbench")),
            PaletteCommand("打开题库", "进入三栏刷题工作区", "solver problem 题库 刷题 题目",
                           lambda: self.navigate("solver")),
            PaletteCommand("打开记录", "查看判题历史、统计与运行日志", "records history stats logs 记录 历史 统计 日志",
                           lambda: self.navigate("records")),
            PaletteCommand("打开设置", "配置模型、解题参数与更新", "settings config 设置 配置 模型",
                           lambda: self.navigate("settings")),
            PaletteCommand("同步官方数据", "刷新题目集、做题状态与提交记录", "sync refresh 同步 刷新 pta 题库",
                           self._on_sync_clicked),
            PaletteCommand("切换浅色 / 深色主题", "立即切换并保存界面外观", "theme dark light 主题 浅色 深色 外观",
                           self._toggle_theme),
            PaletteCommand("检查更新", "从 GitHub Releases 获取最新版本", "update release github 更新 升级 版本",
                           lambda: self.check_updates(manual=True)),
            PaletteCommand("重新观看新手引导", "回顾登录、配置模型与解题流程", "onboarding help guide 引导 帮助 新手",
                           self.show_onboarding),
            PaletteCommand("刷新当前页面", "重新读取当前页面的本地数据", "reload refresh 刷新 页面",
                           self._refresh_current_page),
        ]

    def open_command_palette(self) -> None:
        if self._palette is not None:
            return
        palette = CommandPalette(self, self._palette_commands())
        self._palette = palette
        try:
            palette.exec()
        finally:
            self._palette = None
            palette.deleteLater()

    def _refresh_current_page(self) -> None:
        page = self.stack.currentWidget()
        if page is self.solver:
            self.solver.reload_sets()
            self.topbar.set_status("题库数据已刷新", "ok")
            return
        if page is self.settings_page:
            self._toast("info", "设置无需刷新", "修改后点击底部「保存设置」即可生效")
            return
        reload_fn = getattr(page, "reload", None)
        if callable(reload_fn):
            reload_fn()
            self.topbar.set_status("当前页面已刷新", "ok")

    # --------------------------------------------------------------- settings
    def on_settings_saved(self) -> None:
        try:
            self.coordinator.pool.setMaxThreadCount(int(self.settings.solver.ai_concurrency))
            self.runner.poll_interval = float(self.settings.solver.debug_poll_interval)
            self.runner.debug_timeout = float(self.settings.solver.debug_timeout_sec)
            self.runner.submit_interval = float(self.settings.pta.submit_interval_sec)
        except Exception as exc:  # noqa: BLE001
            logger.warning("应用设置失败: %s", exc)

    # ------------------------------------------------------------------ events
    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._layout_grips()

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            self.topbar.set_maximized(self.isMaximized())
            self._style_root()
            QTimer.singleShot(0, self._layout_grips)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._style_root()
        self._layout_grips()
        apply_window_chrome(self, dark=(palette().name == "dark"))

    def closeEvent(self, event) -> None:  # noqa: N802
        flush = getattr(self.solver, "flush_pending_draft", None)
        if callable(flush):
            flush()
        self.coordinator.stop()
        if self._sync_thread is not None and self._sync_thread.isRunning():
            self._sync_thread.requestInterruption()
            self._sync_thread.wait(5000)
        self.login_flow.cleanup()
        self.session.client.close()
        super().closeEvent(event)

    def _toast(self, kind: str, title: str, content: str) -> None:
        toast(self, kind, title, content)

    # ---------------------------------------------------------- error dialog
    def _on_unhandled_error(self, summary: str, detail: str) -> None:
        """Called on the UI thread for any unhandled exception (see ``app.infra.errors``)."""
        if self._error_dialog_open:
            logger.warning("错误弹窗已打开，跳过重复提示: %s", summary)
            return
        self._error_dialog_open = True

        def present() -> None:
            try:
                if not self.isVisible():
                    return
                MessageBox.error(
                    self,
                    "出现了一点问题",
                    f"刚才的操作没有完成，但应用会继续运行。\n\n{summary}",
                    detail=detail,
                )
            finally:
                self._error_dialog_open = False

        QTimer.singleShot(0, present)
