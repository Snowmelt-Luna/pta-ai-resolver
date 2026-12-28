"""设置页：模型与连接 / 解题 / 外观 / 账号 + 吸底保存条。"""

from __future__ import annotations

import tempfile
import time
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import ComboBox, DoubleSpinBox, LineEdit, PasswordLineEdit, SpinBox, SwitchButton

from app import __version__
from app.core.events import bus
from app.core.pta.compilers import COMPILERS, sort_codes
from app.core.pta.compilers import label as compiler_label
from app.core.solver.provider import API_KEY_SECRET, CloudProvider
from app.core.tasks import run_async
from app.infra.config import API_PRESETS, Settings, save_settings
from app.infra.secure_store import SecretStore
from app.ui.theme.theme_manager import ThemeManager, theme_signals
from app.ui.theme.tokens import palette
from app.ui.widgets.components import (
    Card,
    FlatButton,
    PageHeader,
    PageScroll,
    SegmentedControl,
    StatusPill,
    refresh_children,
    style_label,
)
from app.ui.widgets.message_box import MessageBox
from app.ui.widgets.toast import toast


def _spin(width: int = 120) -> SpinBox:
    box = SpinBox()
    box.setFixedWidth(width)
    box.setFixedHeight(34)
    return box


def _dspin(width: int = 120) -> DoubleSpinBox:
    box = DoubleSpinBox()
    box.setFixedWidth(width)
    box.setFixedHeight(34)
    box.setDecimals(1)
    return box


def _set_switch(switch: SwitchButton, value: bool) -> None:
    switch.blockSignals(True)
    switch.setChecked(bool(value))
    switch.blockSignals(False)


class SettingsPage(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._card_titles: list[QLabel] = []
        self._card_subs: list[QLabel] = []
        self._row_labels: list[QLabel] = []
        self._row_hints: list[QLabel] = []
        self._account_labels: list[QLabel] = []
        self._theme_applied = ""
        self._test_token = 0
        self._testing = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.scroll = PageScroll(self, margins=(28, 16, 28, 14), spacing=12)
        outer.addWidget(self.scroll, 1)
        body = self.scroll.body

        self.header = PageHeader("设置", "模型、解题与账号 · 修改后点击底部保存生效")
        body.addWidget(self.header)

        body.addWidget(self._build_model_card())
        body.addWidget(self._build_solver_card())
        body.addLayout(self._build_bottom_row())
        body.addStretch(1)

        outer.addWidget(self._build_save_bar())

        bus.session_changed.connect(lambda _ok: self._update_account())
        theme_signals.changed.connect(self._apply_theme)
        self._wire()
        self._apply_theme()
        self._load()

    # ------------------------------------------------------------------ build
    def _card(self, title: str, subtitle: str) -> Card:
        card = Card(padding=13)
        card.body.setSpacing(0)
        title_label = QLabel(title, card)
        sub_label = QLabel(subtitle, card)
        card.body.addWidget(title_label)
        card.body.addWidget(sub_label)
        card.body.addSpacing(2)
        self._card_titles.append(title_label)
        self._card_subs.append(sub_label)
        return card

    def _add_row(self, card: Card, label_text: str, control: QWidget, hint: str = "") -> None:
        row = QFrame(card)
        row.setObjectName("formRow")
        row.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 5, 0, 5)
        layout.setSpacing(14)
        label = QLabel(label_text, row)
        label.setFixedWidth(168)
        layout.addWidget(label)
        layout.addWidget(control)
        hint_label = None
        if hint:
            hint_label = QLabel(hint, row)
            layout.addWidget(hint_label)
            self._row_hints.append(hint_label)
        layout.addStretch(1)
        card.body.addWidget(row)
        self._row_labels.append(label)

    def _build_model_card(self) -> Card:
        card = self._card(
            "模型与连接",
            "OpenAI 兼容接口 · API Key 由 Windows DPAPI 加密保存，不回显明文",
        )
        preset_holder = QWidget(card)
        preset_layout = QHBoxLayout(preset_holder)
        preset_layout.setContentsMargins(0, 0, 0, 0)
        preset_layout.setSpacing(8)
        self.preset_combo = ComboBox(preset_holder)
        self.preset_combo.setFixedWidth(220)
        self.preset_combo.setFixedHeight(34)
        for name in API_PRESETS:
            self.preset_combo.addItem(name, userData=name)
        self.test_button = FlatButton("测试连接", "secondary", preset_holder)
        self.conn_pill = StatusPill("", "unchecked", preset_holder)
        self.conn_pill.setVisible(False)
        self.conn_hint = QLabel("", preset_holder)
        self._row_hints.append(self.conn_hint)
        preset_layout.addWidget(self.preset_combo)
        preset_layout.addWidget(self.test_button)
        preset_layout.addWidget(self.conn_pill)
        preset_layout.addWidget(self.conn_hint)
        self._add_row(card, "服务商预设", preset_holder)

        self.base_url_edit = LineEdit(card)
        self.base_url_edit.setFixedWidth(400)
        self.base_url_edit.setFixedHeight(34)
        self.base_url_edit.setPlaceholderText("https://api.example.com/v1")
        self._add_row(card, "Base URL", self.base_url_edit)

        self.model_edit = LineEdit(card)
        self.model_edit.setFixedWidth(240)
        self.model_edit.setFixedHeight(34)
        self.model_edit.setPlaceholderText("模型名称")
        self._add_row(card, "模型", self.model_edit, "支持视觉输入的模型可直接读取含图片的题面")

        self.api_key_edit = PasswordLineEdit(card)
        self.api_key_edit.setFixedWidth(400)
        self.api_key_edit.setFixedHeight(34)
        self.api_key_edit.setPlaceholderText("填写 API Key")
        self._add_row(card, "API Key", self.api_key_edit, "留空则不修改")
        return card

    def _build_solver_card(self) -> Card:
        card = self._card(
            "解题",
            "验证走 PTA 在线调试（不计分、与评测机同环境、不依赖本机编译器）",
        )
        self.compiler_combo = ComboBox(card)
        self.compiler_combo.setFixedWidth(220)
        self.compiler_combo.setFixedHeight(34)
        for code in sort_codes(list(COMPILERS)):
            self.compiler_combo.addItem(compiler_label(code), userData=code)
        self._add_row(card, "默认语言", self.compiler_combo, "语言列表取自题目集实际开放的编译器")

        self.concurrency_spin = _spin()
        self.concurrency_spin.setRange(1, 8)
        self._add_row(card, "AI 并发", self.concurrency_spin, "批量解题时并发生成代码的数量")

        self.rounds_spin = _spin()
        self.rounds_spin.setRange(1, 10)
        self._add_row(card, "最大修复轮次", self.rounds_spin, "在线调试失败后回灌重试的次数")

        self.debug_timeout_spin = _dspin()
        self.debug_timeout_spin.setRange(5.0, 120.0)
        self.debug_timeout_spin.setSingleStep(1.0)
        self.debug_timeout_spin.setDecimals(0)
        self.debug_timeout_spin.setSuffix(" 秒")
        self._add_row(card, "调试超时", self.debug_timeout_spin, "等待在线调试结果的最长时间")

        self.interval_spin = _dspin()
        self.interval_spin.setRange(0.2, 30.0)
        self.interval_spin.setSingleStep(0.1)
        self.interval_spin.setSuffix(" 秒")
        self._add_row(card, "提交间隔", self.interval_spin, "提交与调试之间的最小间隔，避免触发平台限频")

        self.auto_submit_switch = SwitchButton(card)
        self._add_row(card, "样例通过后自动提交", self.auto_submit_switch,
                      "默认关闭；开启后编程题样例全通过会自动正式提交到 PTA")

        self.auto_write_switch = SwitchButton(card)
        self._add_row(card, "客观题自动写入", self.auto_write_switch,
                      "默认关闭；开启后客观题答案自动生成即按题型整卷写入 PTA")
        return card

    def _build_bottom_row(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(16)

        theme_card = self._card(
            "外观、更新与引导",
            "主题切换即时预览；更新检查仅读取公开的 GitHub Releases，不会自动下载或安装",
        )
        theme_row = QFrame(theme_card)
        theme_row.setObjectName("formRow")
        theme_row.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        theme_layout = QHBoxLayout(theme_row)
        theme_layout.setContentsMargins(0, 6, 0, 6)
        theme_layout.setSpacing(14)
        theme_label = QLabel("主题", theme_row)
        theme_label.setFixedWidth(80)
        self.theme_seg = SegmentedControl(theme_row)
        self.theme_seg.add_item("AUTO", "跟随系统")
        self.theme_seg.add_item("LIGHT", "浅色")
        self.theme_seg.add_item("DARK", "深色")
        theme_layout.addWidget(theme_label)
        theme_layout.addWidget(self.theme_seg)
        theme_layout.addStretch(1)
        theme_card.body.addWidget(theme_row)
        self._row_labels.append(theme_label)

        guide_row = QFrame(theme_card)
        guide_row.setObjectName("formRow")
        guide_row.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        guide_layout = QHBoxLayout(guide_row)
        guide_layout.setContentsMargins(0, 6, 0, 6)
        guide_layout.setSpacing(14)
        guide_label = QLabel("新手引导", guide_row)
        guide_label.setFixedWidth(80)
        self.guide_button = FlatButton("重新观看新手引导", "secondary", guide_row, small=True)
        self.guide_button.clicked.connect(self._on_show_guide)
        guide_layout.addWidget(guide_label)
        guide_layout.addWidget(self.guide_button)
        guide_layout.addStretch(1)
        theme_card.body.addWidget(guide_row)
        self._row_labels.append(guide_label)

        auto_update_row = QFrame(theme_card)
        auto_update_row.setObjectName("formRow")
        auto_update_row.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        auto_layout = QHBoxLayout(auto_update_row)
        auto_layout.setContentsMargins(0, 6, 0, 6)
        auto_layout.setSpacing(14)
        auto_label = QLabel("自动检查更新", auto_update_row)
        auto_label.setFixedWidth(80)
        self.auto_update_switch = SwitchButton(auto_update_row)
        auto_hint = QLabel("每 24 小时最多一次，可随时关闭", auto_update_row)
        auto_layout.addWidget(auto_label)
        auto_layout.addWidget(self.auto_update_switch)
        auto_layout.addWidget(auto_hint)
        auto_layout.addStretch(1)
        theme_card.body.addWidget(auto_update_row)
        self._row_labels.append(auto_label)
        self._row_hints.append(auto_hint)

        update_row = QFrame(theme_card)
        update_row.setObjectName("formRow")
        update_row.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        update_layout = QHBoxLayout(update_row)
        update_layout.setContentsMargins(0, 6, 0, 6)
        update_layout.setSpacing(14)
        update_label = QLabel("版本更新", update_row)
        update_label.setFixedWidth(80)
        self.update_button = FlatButton("检查更新", "secondary", update_row, small=True)
        self.update_button.clicked.connect(self._on_check_update)
        self.update_pill = StatusPill(f"当前 v{__version__}", "neutral", update_row)
        update_layout.addWidget(update_label)
        update_layout.addWidget(self.update_button)
        update_layout.addWidget(self.update_pill)
        update_layout.addStretch(1)
        theme_card.body.addWidget(update_row)
        self._row_labels.append(update_label)

        account_card = self._card("账号", "会话由内置登录窗口获取并加密保存")
        account_row = QWidget(account_card)
        account_layout = QHBoxLayout(account_row)
        account_layout.setContentsMargins(0, 6, 0, 6)
        account_layout.setSpacing(10)
        texts = QVBoxLayout()
        texts.setContentsMargins(0, 0, 0, 0)
        texts.setSpacing(1)
        self.account_name = QLabel("未登录", account_row)
        self.account_sub = QLabel("登录后可同步题库与提交记录", account_row)
        texts.addWidget(self.account_name)
        texts.addWidget(self.account_sub)
        self.account_pill = StatusPill("未登录", "unanswered", account_row)
        self.logout_button = FlatButton("退出登录", "secondary", account_row, small=True)
        self.logout_button.clicked.connect(self._on_logout)
        account_layout.addLayout(texts, 1)
        account_layout.addWidget(self.account_pill)
        account_layout.addWidget(self.logout_button)
        account_card.body.addWidget(account_row)
        self._account_labels = [self.account_sub]

        row.addWidget(theme_card, 52)
        row.addWidget(account_card, 48)
        return row

    def set_update_state(self, info) -> None:
        """Reflect the latest update-check result in the settings card."""
        if getattr(info, "has_update", False):
            self.update_pill.set_tone("accent", f"发现 v{info.version}")
            self.update_button.setText("查看更新")
        else:
            self.update_pill.set_tone("accepted", f"已是最新 · v{__version__}")
            self.update_button.setText("检查更新")

    def _build_save_bar(self) -> QWidget:
        bar = QWidget(self)
        bar.setObjectName("saveBar")
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        bar.setFixedHeight(64)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(28, 0, 28, 0)
        layout.setSpacing(10)
        self.save_hint = QLabel("修改后点击保存生效 · 主题切换即时预览", bar)
        self.reset_button = FlatButton("恢复默认", "ghost", bar)
        self.save_button = FlatButton("保存设置", "primary", bar)
        self.reset_button.clicked.connect(self._on_reset)
        self.save_button.clicked.connect(self._on_save)
        layout.addWidget(self.save_hint)
        layout.addStretch(1)
        layout.addWidget(self.reset_button)
        layout.addWidget(self.save_button)
        return bar

    def _wire(self) -> None:
        self.preset_combo.currentIndexChanged.connect(self._on_preset_changed)
        self.test_button.clicked.connect(self._on_test)
        self.theme_seg.changed.connect(self._on_theme_changed)
        self.update_button.clicked.connect(self._on_check_update)
        self.base_url_edit.textEdited.connect(self._invalidate_connection)
        self.model_edit.textEdited.connect(self._invalidate_connection)
        self.api_key_edit.textEdited.connect(self._invalidate_connection)

    def _invalidate_connection(self, *_args) -> None:
        """Any edit makes an earlier connection-test result stale."""
        self._test_token += 1
        self._testing = False
        self.test_button.setEnabled(True)
        self.conn_pill.setVisible(False)
        self.conn_hint.setText("")

    # ------------------------------------------------------------------ theme
    def _apply_theme(self) -> None:
        pal = palette()
        self.scroll.apply_theme()
        self.header.apply_theme()
        self.setStyleSheet(
            f"QFrame#formRow {{ border-top: 1px solid {pal.border}; background: transparent; }}"
        )
        bar = self.findChild(QWidget, "saveBar")
        if bar is not None:
            bar.setStyleSheet(
                f"QWidget#saveBar {{ background: {pal.surface}; border-top: 1px solid {pal.border}; }}"
            )
        for label in self._card_titles:
            style_label(label, color=pal.text, size=14, weight=700)
        for label in self._card_subs:
            style_label(label, color=pal.text_tertiary, size=12)
        for label in self._row_labels:
            style_label(label, color=pal.text_secondary, size=12)
        for label in self._row_hints:
            style_label(label, color=pal.text_tertiary, size=11)
        style_label(self.account_name, color=pal.text, size=13, weight=600)
        style_label(self.account_sub, color=pal.text_tertiary, size=11)
        style_label(self.save_hint, color=pal.text_secondary, size=12)
        refresh_children(self)

    # ------------------------------------------------------------------- data
    def _load(self) -> None:
        settings = self.settings()
        series = list(API_PRESETS)
        preset_index = series.index(settings.api.preset) if settings.api.preset in series else 0
        self.preset_combo.blockSignals(True)
        self.preset_combo.setCurrentIndex(preset_index)
        self.preset_combo.blockSignals(False)
        self.base_url_edit.setText(settings.api.base_url)
        self.model_edit.setText(settings.api.model)
        has_key = bool(SecretStore().get(API_KEY_SECRET))
        self.api_key_edit.clear()
        self.api_key_edit.setPlaceholderText("已保存（留空则不修改）" if has_key else "填写 API Key")

        index = self.compiler_combo.findData(settings.solver.default_compiler)
        if index >= 0:
            self.compiler_combo.setCurrentIndex(index)
        self.concurrency_spin.setValue(settings.solver.ai_concurrency)
        self.rounds_spin.setValue(settings.solver.max_fix_rounds)
        self.debug_timeout_spin.setValue(settings.solver.debug_timeout_sec)
        self.interval_spin.setValue(settings.pta.submit_interval_sec)
        _set_switch(self.auto_submit_switch, settings.automation.auto_submit_programming)
        _set_switch(self.auto_write_switch, settings.automation.auto_write_objective)
        _set_switch(self.auto_update_switch, settings.updates.auto_check)
        self.theme_seg.set_current(settings.theme, emit=False)
        self._update_account()
        self._invalidate_connection()

    def settings(self) -> Settings:
        owner = self.window()
        current = getattr(owner, "settings", None)
        if isinstance(current, Settings):
            return current
        return Settings()

    def _collect(self) -> Settings:
        settings = self.settings().model_copy(deep=True)
        settings.theme = self.theme_seg.current() or settings.theme
        settings.api.preset = self.preset_combo.currentText() or settings.api.preset
        settings.api.base_url = self.base_url_edit.text().strip()
        settings.api.model = self.model_edit.text().strip()
        settings.solver.default_compiler = str(
            self.compiler_combo.currentData() or settings.solver.default_compiler
        )
        settings.solver.ai_concurrency = int(self.concurrency_spin.value())
        settings.solver.max_fix_rounds = int(self.rounds_spin.value())
        settings.solver.debug_timeout_sec = float(self.debug_timeout_spin.value())
        settings.pta.submit_interval_sec = float(self.interval_spin.value())
        settings.automation.auto_submit_programming = bool(self.auto_submit_switch.isChecked())
        settings.automation.auto_write_objective = bool(self.auto_write_switch.isChecked())
        settings.updates.auto_check = bool(self.auto_update_switch.isChecked())
        return settings

    def _update_account(self) -> None:
        pal = palette()
        owner = self.window()
        session = getattr(owner, "session", None)
        cookies = getattr(session, "cookies", None) or {}
        logged = bool(cookies)
        name = getattr(owner, "user_name", "") or ("已登录" if logged else "未登录")
        self.account_name.setText(name if logged else "未登录")
        self.account_sub.setText(
            "已登录 · 会话有效，可同步题库与提交记录" if logged else "登录后可同步题库与提交记录"
        )
        self.account_pill.set_tone("accepted" if logged else "unanswered", "已登录" if logged else "未登录")
        self.logout_button.setEnabled(logged)
        style_label(self.account_name, color=pal.text, size=13, weight=600)
        style_label(self.account_sub, color=pal.text_tertiary, size=11)

    # ---------------------------------------------------------------- actions
    def _on_preset_changed(self, _index: int = 0) -> None:
        name = self.preset_combo.currentText()
        preset = API_PRESETS.get(name)
        if preset and (preset["base_url"] or preset["model"]):
            self.base_url_edit.setText(preset["base_url"])
            self.model_edit.setText(preset["model"])
        self._invalidate_connection()

    def _on_theme_changed(self, key: str) -> None:
        self._theme_applied = key
        ThemeManager.apply(key)

    def _on_check_update(self) -> None:
        checker = getattr(self.window(), "check_updates", None)
        if callable(checker):
            checker(manual=True)
            return
        toast(self, "warning", "暂不可用", "当前窗口未提供更新检查能力")

    def _on_reset(self) -> None:
        if not MessageBox.confirm(
            self,
            "恢复默认设置",
            "模型地址、解题参数、更新开关与主题将恢复为默认值；API Key 不会被清除。",
            confirm_text="恢复默认",
            cancel_text="取消",
        ):
            return
        defaults = Settings()
        self.base_url_edit.setText(defaults.api.base_url)
        self.model_edit.setText(defaults.api.model)
        series = list(API_PRESETS)
        self.preset_combo.setCurrentIndex(series.index(defaults.api.preset))
        index = self.compiler_combo.findData(defaults.solver.default_compiler)
        if index >= 0:
            self.compiler_combo.setCurrentIndex(index)
        self.concurrency_spin.setValue(defaults.solver.ai_concurrency)
        self.rounds_spin.setValue(defaults.solver.max_fix_rounds)
        self.debug_timeout_spin.setValue(defaults.solver.debug_timeout_sec)
        self.interval_spin.setValue(defaults.pta.submit_interval_sec)
        _set_switch(self.auto_submit_switch, defaults.automation.auto_submit_programming)
        _set_switch(self.auto_write_switch, defaults.automation.auto_write_objective)
        _set_switch(self.auto_update_switch, defaults.updates.auto_check)
        self.theme_seg.set_current(defaults.theme, emit=False)
        ThemeManager.apply(defaults.theme)
        self._invalidate_connection()
        self._toast("info", "已恢复默认值", "点击「保存设置」后生效")

    def _on_save(self) -> None:
        collected = self._collect()
        if not collected.api.base_url or not collected.api.model:
            self._toast("warning", "请填写完整", "Base URL 与模型名称不能为空")
            return
        try:
            Settings.model_validate(collected.model_dump())
        except ValueError as exc:
            self._toast("warning", "配置不合法", str(exc))
            return
        target = self.settings()
        target.theme = collected.theme
        target.api.preset = collected.api.preset
        target.api.base_url = collected.api.base_url
        target.api.model = collected.api.model
        target.solver.default_compiler = collected.solver.default_compiler
        target.solver.ai_concurrency = collected.solver.ai_concurrency
        target.solver.max_fix_rounds = collected.solver.max_fix_rounds
        target.solver.debug_timeout_sec = collected.solver.debug_timeout_sec
        target.pta.submit_interval_sec = collected.pta.submit_interval_sec
        target.automation.auto_submit_programming = collected.automation.auto_submit_programming
        target.automation.auto_write_objective = collected.automation.auto_write_objective
        target.updates.auto_check = collected.updates.auto_check
        try:
            save_settings(target)
        except OSError as exc:
            self._toast("warning", "保存失败", str(exc))
            return
        key = self.api_key_edit.text().strip()
        if key:
            try:
                SecretStore().set(API_KEY_SECRET, key)
                self.api_key_edit.clear()
                self.api_key_edit.setPlaceholderText("已保存（留空则不修改）")
            except Exception as exc:  # noqa: BLE001
                self._toast("warning", "API Key 保存失败", str(exc))
                return
        ThemeManager.apply(target.theme)
        hook = getattr(self.window(), "on_settings_saved", None)
        if callable(hook):
            hook()
        self._toast("success", "设置已保存", "新的配置已生效")

    def _on_test(self) -> None:
        collected = self._collect()
        key = self.api_key_edit.text().strip() or SecretStore().get(API_KEY_SECRET)
        if not collected.api.base_url or not collected.api.model:
            self._toast("warning", "请填写完整", "Base URL 与模型名称不能为空")
            return
        if not key:
            self.conn_pill.set_tone("starred", "未配置 Key")
            self.conn_pill.setVisible(True)
            self.conn_hint.setText("先在下方填写 API Key")
            return
        self.test_button.setEnabled(False)
        self._testing = True
        token = self._test_token + 1
        self._test_token = token
        self.conn_pill.set_tone("accent", "测试中…")
        self.conn_pill.setVisible(True)
        self.conn_hint.setText("")
        def job():
            with tempfile.TemporaryDirectory(prefix="pta_key_probe_") as probe_dir:
                store = SecretStore(Path(probe_dir) / "secrets.bin")
                store.set(API_KEY_SECRET, key)
                provider = CloudProvider(collected, secrets=store)
                try:
                    started = time.monotonic()
                    reply = provider.chat("You are a connectivity probe. Reply with OK only.", "ping")
                    return time.monotonic() - started, (reply or "").strip()[:40]
                finally:
                    provider.close()

        run_async(
            job,
            on_done=lambda result: self._on_test_done(result, token),
            on_error=lambda message: self._on_test_error(message, token),
        )

    def _on_test_done(self, result, token: int | None = None) -> None:
        if token is not None and token != self._test_token:
            return
        self._testing = False
        self.test_button.setEnabled(True)
        elapsed, reply = result if isinstance(result, tuple) else (0.0, "")
        self.conn_pill.set_tone("accepted", f"连接正常 · {elapsed:.1f}s")
        self.conn_hint.setText(f"模型返回：{reply}" if reply else "模型返回为空")

    def _on_test_error(self, message: str, token: int | None = None) -> None:
        if token is not None and token != self._test_token:
            return
        self._testing = False
        self.test_button.setEnabled(True)
        self.conn_pill.set_tone("wrong", "连接失败")
        self.conn_hint.setText(str(message)[:140])

    def _on_logout(self) -> None:
        requester = getattr(self.window(), "request_logout", None)
        if callable(requester):
            requester()
            return
        logout = getattr(self.window(), "logout", None)
        if callable(logout):
            logout()

    def _on_show_guide(self) -> None:
        guide = getattr(self.window(), "show_onboarding", None)
        if callable(guide):
            guide()

    def _toast(self, kind: str, title: str, content: str) -> None:
        toast(self, kind, title, content)
