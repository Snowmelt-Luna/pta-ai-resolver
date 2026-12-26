"""设置页：模型与连接、自动化、外观与账号，分组卡片 + 底部保存条。"""

from __future__ import annotations

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from qfluentwidgets import ComboBox, DoubleSpinBox, InfoBar, LineEdit, PasswordLineEdit, SpinBox

from app.core.events import bus
from app.infra.config import API_PRESETS, Settings, save_settings
from app.infra.logger import logger
from app.infra.secure_store import SecretStore
from app.ui.theme.theme_manager import ThemeManager
from app.ui.theme.theme_manager import _SCROLLBAR_QSS as _SCROLL_QSS
from app.ui.theme.tokens import (
    FONT_UI,
    RADIUS_MD,
    SPACE_LG,
    SPACE_MD,
    SPACE_SM,
    palette,
)
from app.ui.widgets.components import (
    Card,
    FlatButton,
    PageHeader,
    PageScroll,
    StatusPill,
    apply_page_surface,
)


class _TestWorker(QThread):
    finished_with = pyqtSignal(bool, str)

    def __init__(self, base_url: str, model: str, api_key: str, parent=None) -> None:
        super().__init__(parent)
        self.base_url = base_url
        self.model = model
        self.api_key = api_key

    def run(self) -> None:
        import httpx

        if not self.api_key:
            self.finished_with.emit(False, "未填写 API Key")
            return
        if not self.base_url:
            self.finished_with.emit(False, "未填写 Base URL")
            return
        url = self.base_url.rstrip("/") + "/chat/completions"
        try:
            with httpx.Client(trust_env=True, timeout=25.0) as client:
                resp = client.post(
                    url,
                    headers={"Authorization": f"Bearer {self.api_key}"},
                    json={
                        "model": self.model,
                        "messages": [{"role": "user", "content": "ping"}],
                        "max_tokens": 8,
                    },
                )
            if resp.status_code >= 400:
                self.finished_with.emit(False, f"HTTP {resp.status_code}: {resp.text[:120]}")
            else:
                self.finished_with.emit(True, f"连接成功 · {resp.status_code}")
        except httpx.HTTPError as exc:
            self.finished_with.emit(False, f"网络错误: {exc}")


class SettingsInterface(QWidget):
    def __init__(self, settings: Settings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("settingsInterface")
        self.settings = settings
        self.secrets = SecretStore()
        self._test_worker: _TestWorker | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.scroll = PageScroll(self)
        outer.addWidget(self.scroll, 1)

        content = self.scroll._content
        layout = self.scroll.content_layout
        layout.setContentsMargins(SPACE_LG + 8, SPACE_LG, SPACE_LG + 8, SPACE_LG)
        layout.setSpacing(SPACE_MD)

        self.header = PageHeader("设置", "模型连接、自动化与外观")
        layout.addWidget(self.header)

        # --- 模型与连接 ---
        self.api_card = Card(content, padding=SPACE_LG)
        api_layout = self.api_card.layout_
        api_layout.setSpacing(SPACE_SM)
        self._section_title(api_layout, "模型与连接", self.api_card)

        grid = QGridLayout()
        grid.setHorizontalSpacing(SPACE_MD)
        grid.setVerticalSpacing(SPACE_SM)
        grid.setColumnStretch(1, 1)

        self.preset_combo = ComboBox(self.api_card)
        self.preset_combo.setFixedHeight(32)
        for name in API_PRESETS:
            self.preset_combo.addItem(name)
        self.preset_combo.setCurrentText(settings.api.preset)
        self.preset_combo.currentTextChanged.connect(self._on_preset_changed)

        self.base_url_edit = LineEdit(self.api_card)
        self.base_url_edit.setText(settings.api.base_url)
        self.base_url_edit.setPlaceholderText("https://.../v1")
        self.base_url_edit.setFixedHeight(32)

        self.model_edit = LineEdit(self.api_card)
        self.model_edit.setText(settings.api.model)
        self.model_edit.setPlaceholderText("模型名称")
        self.model_edit.setFixedHeight(32)

        self.api_key_edit = PasswordLineEdit(self.api_card)
        self.api_key_edit.setText(self.secrets.get("api_key"))
        self.api_key_edit.setPlaceholderText("sk-...（DPAPI 加密保存）")
        self.api_key_edit.setFixedHeight(32)

        for row, (label, widget) in enumerate([
            ("服务商预设", self.preset_combo),
            ("Base URL", self.base_url_edit),
            ("模型名称", self.model_edit),
            ("API Key", self.api_key_edit),
        ]):
            grid.addWidget(self._field_label(label, self.api_card), row, 0)
            grid.addWidget(widget, row, 1)
        api_layout.addLayout(grid)

        test_row = QHBoxLayout()
        test_row.setSpacing(SPACE_SM)
        self.test_button = FlatButton("测试连接", "secondary", parent=self.api_card)
        self.test_button.clicked.connect(self._on_test_connection)
        self.test_result = QLabel("", self.api_card)
        self.test_result.setFont(QFont(FONT_UI, 9))
        test_row.addWidget(self.test_button)
        test_row.addWidget(self.test_result, 1)
        api_layout.addLayout(test_row)
        layout.addWidget(self.api_card)

        # --- 自动化与限频 ---
        self.run_card = Card(content, padding=SPACE_LG)
        run_layout = self.run_card.layout_
        run_layout.setSpacing(SPACE_SM)
        self._section_title(run_layout, "自动化与限频", self.run_card)

        run_grid = QGridLayout()
        run_grid.setHorizontalSpacing(SPACE_MD)
        run_grid.setVerticalSpacing(SPACE_SM)
        run_grid.setColumnStretch(1, 1)

        self.mode_combo = ComboBox(self.run_card)
        self.mode_combo.setFixedHeight(32)
        self.mode_combo.addItem("半自动（交卷需确认）", userData="semi")
        self.mode_combo.addItem("可配置全自动（练习集可自动交卷）", userData="auto")
        self.mode_combo.setCurrentIndex(0 if settings.automation.mode == "semi" else 1)

        self.concurrency_spin = SpinBox(self.run_card)
        self.concurrency_spin.setRange(1, 8)
        self.concurrency_spin.setValue(settings.solver.ai_concurrency)
        self.concurrency_spin.setFixedHeight(32)

        self.interval_spin = DoubleSpinBox(self.run_card)
        self.interval_spin.setRange(0.2, 30.0)
        self.interval_spin.setSingleStep(0.1)
        self.interval_spin.setValue(settings.pta.submit_interval_sec)
        self.interval_spin.setFixedHeight(32)

        self.retry_spin = SpinBox(self.run_card)
        self.retry_spin.setRange(1, 10)
        self.retry_spin.setValue(settings.solver.max_fix_rounds)
        self.retry_spin.setFixedHeight(32)

        for row, (label, widget) in enumerate([
            ("交卷模式", self.mode_combo),
            ("AI 并发数", self.concurrency_spin),
            ("提交最小间隔（秒）", self.interval_spin),
            ("样例修复轮次上限", self.retry_spin),
        ]):
            run_grid.addWidget(self._field_label(label, self.run_card), row, 0)
            run_grid.addWidget(widget, row, 1)
        run_layout.addLayout(run_grid)
        layout.addWidget(self.run_card)

        # --- 外观 ---
        self.appearance_card = Card(content, padding=SPACE_LG)
        appearance_layout = self.appearance_card.layout_
        appearance_layout.setSpacing(SPACE_SM)
        self._section_title(appearance_layout, "外观", self.appearance_card)

        theme_row = QHBoxLayout()
        theme_row.setSpacing(SPACE_SM)
        theme_row.addWidget(self._field_label("主题模式", self.appearance_card))
        self.theme_combo = ComboBox(self.appearance_card)
        self.theme_combo.setFixedHeight(32)
        self.theme_combo.setFixedWidth(180)
        for label, value in [("跟随系统", "AUTO"), ("浅色", "LIGHT"), ("深色", "DARK")]:
            self.theme_combo.addItem(label, userData=value)
        self.theme_combo.setCurrentIndex(
            ["AUTO", "LIGHT", "DARK"].index(settings.theme) if settings.theme in ("AUTO", "LIGHT", "DARK") else 0
        )
        self.theme_combo.currentIndexChanged.connect(self._on_theme_changed)
        theme_row.addWidget(self.theme_combo)
        theme_row.addStretch(1)
        appearance_layout.addLayout(theme_row)
        layout.addWidget(self.appearance_card)

        # --- 账号 ---
        self.account_card = Card(content, padding=SPACE_LG)
        account_layout = self.account_card.layout_
        account_layout.setSpacing(SPACE_SM)
        self._section_title(account_layout, "账号", self.account_card)
        account_row = QHBoxLayout()
        account_row.setSpacing(SPACE_SM)
        self.account_status = StatusPill("accepted", "已登录 PTA")
        self.logout_button = FlatButton("退出登录", "danger", parent=self.account_card)
        self.logout_button.clicked.connect(bus.logout_requested.emit)
        account_row.addWidget(self.account_status)
        account_row.addStretch(1)
        account_row.addWidget(self.logout_button)
        account_layout.addLayout(account_row)
        layout.addWidget(self.account_card)

        layout.addStretch(1)
        self._content = content

        # --- Sticky save bar ---
        self.save_bar = QFrame(self)
        self.save_bar.setObjectName("saveBar")
        self.save_bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        save_layout = QHBoxLayout(self.save_bar)
        save_layout.setContentsMargins(SPACE_LG + 8, SPACE_SM, SPACE_LG + 8, SPACE_SM)
        save_layout.setSpacing(SPACE_SM)
        self.save_hint = QLabel("修改后点击保存，凭据会写入本地 DPAPI 加密存储", self.save_bar)
        self.save_hint.setFont(QFont(FONT_UI, 8))
        self.save_button = FlatButton("保存设置", "primary", parent=self.save_bar)
        self.save_button.setFixedWidth(120)
        self.save_button.clicked.connect(self._on_save)
        save_layout.addWidget(self.save_hint, 1)
        save_layout.addWidget(self.save_button)
        outer.addWidget(self.save_bar)

        from app.ui.theme.theme_manager import theme_signals

        theme_signals.changed.connect(self._apply_theme)
        self._apply_theme()
        self._refresh_account()

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _section_title(layout: QVBoxLayout, text: str, parent: QWidget) -> QLabel:
        label = QLabel(text, parent)
        label.setFont(QFont(FONT_UI, 11, QFont.Weight.DemiBold))
        layout.addWidget(label)
        return label

    @staticmethod
    def _field_label(text: str, parent: QWidget) -> QLabel:
        label = QLabel(text, parent)
        label.setFont(QFont(FONT_UI, 9))
        label.setFixedWidth(130)
        return label

    def _apply_theme(self) -> None:
        pal = palette()
        from app.ui.theme.theme_manager import style_scrollbars

        style_scrollbars(self.scroll)
        self.scroll.apply_theme()
        self.scroll.setStyleSheet(self.scroll.styleSheet() + _SCROLL_QSS)
        apply_page_surface(self)
        self._content.setStyleSheet("background: transparent;")
        self.header.apply_theme()
        for card in (self.api_card, self.run_card, self.appearance_card, self.account_card):
            card.apply_theme()
        for label in self._content.findChildren(QLabel):
            weight = label.font().weight()
            if weight == QFont.Weight.DemiBold:
                label.setStyleSheet(f"color: {pal.text}; background: transparent;")
            elif label.text() and label.parent() is not None and label.width() == 130:
                label.setStyleSheet(f"color: {pal.text_secondary}; background: transparent;")
        self.test_result.setStyleSheet(f"color: {pal.text_secondary}; background: transparent;")
        self.save_bar.setStyleSheet(
            f"QFrame#saveBar {{ background: {pal.surface}; border-top: 1px solid {pal.border}; }}"
        )
        self.save_hint.setStyleSheet(f"color: {pal.text_tertiary}; background: transparent;")
        self.account_status.apply_theme()
        for edit in self._content.findChildren(LineEdit):
            edit.setStyleSheet(
                f"LineEdit {{ background: {pal.surface_alt}; color: {pal.text}; "
                f"border: 1px solid {pal.border}; border-radius: {RADIUS_MD}px; padding: 0 8px; }}"
            )
        for edit in self._content.findChildren(PasswordLineEdit):
            edit.setStyleSheet(
                f"LineEdit {{ background: {pal.surface_alt}; color: {pal.text}; "
                f"border: 1px solid {pal.border}; border-radius: {RADIUS_MD}px; padding: 0 8px; }}"
            )

    def _refresh_account(self) -> None:
        window = self.window()
        session = getattr(window, "session", None)
        logged_in = bool(session and session.cookies)
        self.account_status.set_kind("accepted" if logged_in else "unattempted",
                                     "已登录 PTA" if logged_in else "未登录")

    # ------------------------------------------------------------------ actions
    def _on_theme_changed(self, _index: int) -> None:
        mode = str(self.theme_combo.currentData())
        ThemeManager.apply(mode)
        self.settings.theme = mode  # type: ignore[assignment]
        save_settings(self.settings)
        bus.status_changed.emit(f"主题已切换：{mode}")

    def _on_preset_changed(self, name: str) -> None:
        preset = API_PRESETS.get(name)
        if preset and preset["base_url"]:
            self.base_url_edit.setText(preset["base_url"])
            self.model_edit.setText(preset["model"])

    def _on_test_connection(self) -> None:
        if self._test_worker is not None and self._test_worker.isRunning():
            return
        self.test_result.setText("正在测试…")
        self.test_result.setStyleSheet(f"color: {palette().text_secondary};")
        self.test_button.setEnabled(False)
        self._test_worker = _TestWorker(
            self.base_url_edit.text().strip(),
            self.model_edit.text().strip(),
            self.api_key_edit.text().strip(),
            self,
        )
        self._test_worker.finished_with.connect(self._on_test_done)
        self._test_worker.start()

    def _on_test_done(self, ok: bool, message: str) -> None:
        self.test_button.setEnabled(True)
        pal = palette()
        self.test_result.setText(message[:120])
        self.test_result.setStyleSheet(
            f"color: {pal.success if ok else pal.danger}; background: transparent;"
        )

    def _on_save(self) -> None:
        self.settings.theme = str(self.theme_combo.currentData())  # type: ignore[assignment]
        self.settings.api.preset = self.preset_combo.currentText()
        self.settings.api.base_url = self.base_url_edit.text().strip()
        self.settings.api.model = self.model_edit.text().strip()
        self.settings.automation.mode = self.mode_combo.currentData()  # type: ignore[assignment]
        self.settings.solver.ai_concurrency = self.concurrency_spin.value()
        self.settings.pta.submit_interval_sec = self.interval_spin.value()
        self.settings.solver.max_fix_rounds = self.retry_spin.value()

        save_settings(self.settings)
        ThemeManager.apply(self.settings.theme)
        self.secrets.set("api_key", self.api_key_edit.text().strip())
        logger.info("设置已保存")
        InfoBar.success("已保存", "配置与加密凭据已写入本地", parent=self)
        window = self.window()
        overview = getattr(window, "overview_interface", None)
        if overview is not None:
            overview.reload()
