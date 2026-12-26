"""Main window: QFluentWidgets navigation shell with a flat, custom-painted page area."""

from __future__ import annotations

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QApplication

from qfluentwidgets import FluentIcon as FIF
from qfluentwidgets import FluentWindow, NavigationItemPosition, qconfig

from app.core.coordinator import TaskCoordinator
from app.core.events import bus
from app.core.feedback_loop import FeedbackLoop
from app.core.pta.client import PtaClient
from app.core.pta.login import LoginFlow
from app.core.pta.session import SessionKeeper
from app.core.pta.submitter import Submitter
from app.infra.config import Settings, load_settings
from app.infra.db import init_db
from app.infra.logger import logger
from app.ui.interface.exams_interface import ExamsInterface
from app.ui.interface.history_interface import HistoryInterface
from app.ui.interface.overview_interface import OverviewInterface
from app.ui.interface.settings_interface import SettingsInterface
from app.ui.interface.solver_interface import SolverInterface
from app.ui.theme.theme_manager import ThemeManager, theme_signals
from app.ui.theme.tokens import palette


class MainWindow(FluentWindow):
    def __init__(self, settings: Settings | None = None) -> None:
        super().__init__()
        self.settings = settings or load_settings()
        ThemeManager.apply(self.settings.theme)

        self.setWindowTitle("PTA AI Resolver")
        self.resize(1320, 820)
        self.setMinimumSize(1080, 700)
        self.setMicaEffectEnabled(False)

        self.session = SessionKeeper(self.settings)
        self.login_flow = LoginFlow(self.settings, self.session, self)
        self.pta_client = PtaClient(self.session)
        self.coordinator = TaskCoordinator(self.settings, self)
        self.submitter = Submitter(self.session, self.settings)
        self.feedback_loop = FeedbackLoop(self.settings, self.session, self.submitter)

        # Hidden fetch helper: owns the network worker for refreshing problem sets.
        self.exams_interface = ExamsInterface(self.settings, self.session, self)
        self.exams_interface.hide()

        self.overview_interface = OverviewInterface(
            self.settings, self.session, self.pta_client, self
        )
        self.solver_interface = SolverInterface(
            self.settings, self.coordinator, self.submitter, self.feedback_loop, self
        )
        self.history_interface = HistoryInterface(self)
        self.settings_interface = SettingsInterface(self.settings, self)

        self.navigationInterface.setExpandWidth(196)
        self.navigationInterface.setMinimumExpandWidth(1080)
        self.navigationInterface.expand(useAni=False)
        self.navigationInterface.setCollapsible(False)

        self.addSubInterface(self.overview_interface, FIF.HOME, "工作台")
        self.addSubInterface(self.solver_interface, FIF.CODE, "题库")
        self.addSubInterface(self.history_interface, FIF.HISTORY, "记录")
        self.navigationInterface.addSeparator()
        self.addSubInterface(
            self.settings_interface,
            FIF.SETTING,
            "设置",
            position=NavigationItemPosition.BOTTOM,
        )

        self.stackedWidget.currentChanged.connect(self._on_page_changed)
        self.login_flow.succeeded.connect(self._on_login_succeeded)
        self.login_flow.cancelled.connect(self._on_login_cancelled)
        self.login_flow.failed.connect(self._on_login_failed)
        bus.logout_requested.connect(self._on_logout_requested)
        bus.session_changed.connect(self._on_session_changed)
        theme_signals.changed.connect(self._apply_theme)

        init_db()
        self._apply_theme()
        logger.info("主窗口初始化完成 · 主题=%s", self.settings.theme)
        QTimer.singleShot(0, self._ensure_session)

    # ----------------------------------------------------------------- theme
    def _apply_theme(self) -> None:
        pal = palette()
        self.setCustomBackgroundColor(QColor(pal.bg), QColor(pal.bg))
        self.navigationInterface.setStyleSheet(
            f"NavigationInterface {{ background: transparent; }}"
        )

    # --------------------------------------------------------------- session
    def _ensure_session(self) -> None:
        if self.session.load_from_store() and self.session.is_ready():
            self._on_login_succeeded(self.session.cookies)
        else:
            self.login_flow.start()

    def _on_login_succeeded(self, cookies: dict) -> None:
        bus.session_changed.emit(True)
        bus.status_changed.emit("已登录 PTA")
        logger.info("会话就绪，可拉取题目集")

    def _on_login_cancelled(self) -> None:
        bus.session_changed.emit(False)
        bus.status_changed.emit("未登录 · 可随时在设置页重新登录")

    def _on_login_failed(self, reason: str) -> None:
        bus.session_changed.emit(False)
        bus.status_changed.emit(f"登录失败: {reason}")

    def _on_logout_requested(self) -> None:
        self.session.clear()
        self.login_flow.start()

    def _on_session_changed(self, logged_in: bool) -> None:
        if logged_in:
            # Pull official problem sets, missing problem bodies and the user's
            # real submission history so every progress figure is authoritative.
            self.exams_interface.refresh_all()

    def _on_page_changed(self, index: int) -> None:
        widget = self.stackedWidget.widget(index)
        if widget is self.overview_interface:
            self.overview_interface.reload()
        elif widget is self.history_interface:
            self.history_interface.reload()
        elif widget is self.solver_interface:
            self.solver_interface.reload_sets()

    def closeEvent(self, event) -> None:  # type: ignore[override]
        self.coordinator.stop()
        self.login_flow.cleanup()
        self.session.client.close()
        logger.info("主窗口关闭")
        super().closeEvent(event)
