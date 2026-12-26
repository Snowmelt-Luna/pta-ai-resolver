"""Functional settings page: theme, cloud API preset, automation and throttling."""

from __future__ import annotations

from PyQt6.QtWidgets import QFormLayout, QVBoxLayout, QWidget

from qfluentwidgets import (
    BodyLabel,
    CardWidget,
    ComboBox,
    DoubleSpinBox,
    InfoBar,
    LineEdit,
    PasswordLineEdit,
    PrimaryPushButton,
    SpinBox,
    SubtitleLabel,
    TitleLabel,
)

from app.core.events import bus
from app.infra.config import API_PRESETS, Settings, load_settings, save_settings
from app.infra.logger import logger
from app.infra.secure_store import SecretStore
from app.ui.theme.theme_manager import ThemeManager


class SettingsInterface(QWidget):
    def __init__(self, settings: Settings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("settingsInterface")
        self.settings = settings
        self.secrets = SecretStore()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(36, 28, 36, 28)
        outer.setSpacing(18)
        outer.addWidget(TitleLabel("设置"))

        # --- Appearance ---
        theme_card = CardWidget(self)
        theme_form = QFormLayout(theme_card)
        theme_form.setContentsMargins(24, 20, 24, 20)
        theme_form.setSpacing(12)
        theme_form.addRow(SubtitleLabel("外观"), None)
        self.theme_combo = ComboBox(theme_card)
        self.theme_combo.setFixedHeight(34)
        for label, value in [("跟随系统", "AUTO"), ("浅色", "LIGHT"), ("深色", "DARK")]:
            self.theme_combo.addItem(label, userData=value)
        self.theme_combo.setCurrentIndex(
            max(0, [item for item in ["AUTO", "LIGHT", "DARK"]].index(settings.theme))
        )
        self.theme_combo.currentIndexChanged.connect(self._on_theme_changed)
        theme_form.addRow("主题模式", self.theme_combo)
        outer.addWidget(theme_card)

        # --- Cloud API ---
        api_card = CardWidget(self)
        api_form = QFormLayout(api_card)
        api_form.setContentsMargins(24, 20, 24, 20)
        api_form.setSpacing(12)
        api_form.addRow(SubtitleLabel("云端 AI 模型（OpenAI 兼容）"), None)

        self.preset_combo = ComboBox(api_card)
        self.preset_combo.setFixedHeight(34)
        for name in API_PRESETS:
            self.preset_combo.addItem(name)
        self.preset_combo.setCurrentText(settings.api.preset)
        self.preset_combo.currentTextChanged.connect(self._on_preset_changed)

        self.base_url_edit = LineEdit(api_card)
        self.base_url_edit.setText(settings.api.base_url)
        self.base_url_edit.setPlaceholderText("https://.../v1")

        self.model_edit = LineEdit(api_card)
        self.model_edit.setText(settings.api.model)
        self.model_edit.setPlaceholderText("model name")

        self.api_key_edit = PasswordLineEdit(api_card)
        self.api_key_edit.setText(self.secrets.get("api_key"))
        self.api_key_edit.setPlaceholderText("sk-...（DPAPI 加密保存）")

        api_form.addRow("服务商预设", self.preset_combo)
        api_form.addRow("Base URL", self.base_url_edit)
        api_form.addRow("模型名称", self.model_edit)
        api_form.addRow("API Key", self.api_key_edit)
        outer.addWidget(api_card)

        # --- Automation & throttling ---
        run_card = CardWidget(self)
        run_form = QFormLayout(run_card)
        run_form.setContentsMargins(24, 20, 24, 20)
        run_form.setSpacing(12)
        run_form.addRow(SubtitleLabel("自动化与限频"), None)

        self.mode_combo = ComboBox(run_card)
        self.mode_combo.setFixedHeight(34)
        self.mode_combo.addItem("半自动（交卷需确认）", userData="semi")
        self.mode_combo.addItem("可配置全自动（练习集可自动交卷）", userData="auto")
        self.mode_combo.setCurrentIndex(0 if settings.automation.mode == "semi" else 1)

        self.concurrency_spin = SpinBox(run_card)
        self.concurrency_spin.setRange(1, 8)
        self.concurrency_spin.setValue(settings.solver.ai_concurrency)

        self.interval_spin = DoubleSpinBox(run_card)
        self.interval_spin.setRange(0.2, 30.0)
        self.interval_spin.setSingleStep(0.1)
        self.interval_spin.setValue(settings.pta.submit_interval_sec)

        self.retry_spin = SpinBox(run_card)
        self.retry_spin.setRange(1, 10)
        self.retry_spin.setValue(settings.solver.max_fix_rounds)

        run_form.addRow("交卷模式", self.mode_combo)
        run_form.addRow("AI 并发数", self.concurrency_spin)
        run_form.addRow("提交最小间隔（秒）", self.interval_spin)
        run_form.addRow("样例修复轮次上限", self.retry_spin)
        outer.addWidget(run_card)

        self.save_button = PrimaryPushButton("保存设置", self)
        self.save_button.setFixedWidth(160)
        self.save_button.clicked.connect(self._on_save)
        outer.addWidget(self.save_button)

        self.logout_button = PrimaryPushButton("退出登录", self)
        self.logout_button.setFixedWidth(160)
        self.logout_button.clicked.connect(bus.logout_requested.emit)
        outer.addWidget(self.logout_button)
        outer.addStretch(1)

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
