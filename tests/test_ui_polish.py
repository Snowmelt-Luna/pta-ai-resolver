"""UI shell polish tests: fonts, 1920x1080 geometry, empty states, dialogs, errors."""

from __future__ import annotations

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PyQt6.QtGui import QFontDatabase  # noqa: E402
from PyQt6.QtWidgets import QApplication, QWidget  # noqa: E402

from app.infra import errors  # noqa: E402
from app.infra.config import Settings, load_settings, save_settings  # noqa: E402
from app.ui.theme import fonts as fonts_module  # noqa: E402
from app.ui.theme.tokens import FONT_STACK, FONT_UI  # noqa: E402
from app.ui.window_geometry import (  # noqa: E402
    DEFAULT_WINDOW_HEIGHT,
    DEFAULT_WINDOW_WIDTH,
    centered_position,
    default_window_size,
    logical_default_size,
)
from app.ui.widgets.components import EmptyState  # noqa: E402
from app.ui.widgets.message_box import MessageBox  # noqa: E402
from app.ui.widgets.onboarding import STEPS, OnboardingDialog  # noqa: E402
from app.ui.widgets.statement_view import StatementView  # noqa: E402
from app.ui.widgets.toast import ToastHost, toast  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv[:1])
    yield app


def test_default_window_size_prefers_1920x1080() -> None:
    assert (DEFAULT_WINDOW_WIDTH, DEFAULT_WINDOW_HEIGHT) == (1920, 1080)
    assert default_window_size(2560, 1400) == (1920, 1080)
    assert default_window_size(3840, 2160) == (1920, 1080)


def test_default_window_size_clamps_to_available_area() -> None:
    assert default_window_size(1920, 1040) == (1920, 1040)
    assert default_window_size(1366, 728) == (1366, 728)
    assert centered_position(0, 0, 2560, 1400, 1920, 1080) == (320, 160)
    assert centered_position(0, 0, 1920, 1040, 1920, 1040) == (0, 0)


def test_default_window_size_is_1920x1080_device_pixels() -> None:
    # 150% display: logical 1280x720 renders as exactly 1920x1080 physical pixels.
    assert logical_default_size(1.5) == (1280, 720)
    assert default_window_size(1707, 1019, 1.5) == (1280, 720)
    assert logical_default_size(2.0) == (960, 540)
    assert default_window_size(1000, 800, 2.0) == (960, 540)
    assert logical_default_size(1.25) == (1536, 864)
    # Never larger than the available desktop.
    assert default_window_size(800, 500, 2.0) == (800, 500)


def test_default_window_size_is_1920x1080_device_pixels() -> None:
    # 150% display: logical 1280x720 renders as exactly 1920x1080 physical pixels.
    assert logical_default_size(1.5) == (1280, 720)
    assert default_window_size(1707, 1019, 1.5) == (1280, 720)
    assert logical_default_size(2.0) == (960, 540)
    assert default_window_size(1000, 800, 2.0) == (960, 540)
    assert logical_default_size(1.25) == (1536, 864)
    # Never larger than the available desktop.
    assert default_window_size(800, 500, 2.0) == (800, 500)


def test_settings_onboarding_flag_roundtrip(tmp_path) -> None:
    assert Settings().onboarding_done is False
    save_settings(Settings(onboarding_done=True))
    assert load_settings().onboarding_done is True


def test_font_tokens_use_harmony() -> None:
    assert FONT_UI == "HarmonyOS Sans SC"
    assert FONT_STACK.startswith("'HarmonyOS Sans SC'")
    assert "Microsoft YaHei UI" in FONT_STACK


def test_bundled_fonts_load(qapp) -> None:
    directory = fonts_module.fonts_dir()
    for name in ("HarmonyOS_Sans_SC_Regular.ttf", "HarmonyOS_Sans_SC_Medium.ttf", "HarmonyOS_Sans_SC_Bold.ttf"):
        assert (directory / name).is_file(), name
    assert fonts_module.load_ui_fonts() is True
    assert FONT_UI in QFontDatabase.families()
    assert fonts_module.ui_font_stack().startswith("'HarmonyOS Sans SC'")
    assert fonts_module.app_font(10).family() == FONT_UI


def test_empty_state_message_and_action(qapp) -> None:
    clicked: list[str] = []
    state = EmptyState(
        "还没有题目集",
        "同步后显示",
        "立即同步",
        icon="sync",
        tone="accent",
        action=lambda: clicked.append("sync"),
    )
    assert state.title_label.text() == "还没有题目集"
    assert state.hint_label.isVisibleTo(state) is True
    assert state.action is not None
    state.action.click()
    assert clicked == ["sync"]

    state.set_message("没有匹配的题目", "换个条件")
    assert state.title_label.text() == "没有匹配的题目"
    state.set_action("")
    assert state.action is None

    state.set_message("空白", "")
    assert state.hint_label.isHidden() is True


def test_message_box_confirm_and_copy(qapp) -> None:
    dialog = MessageBox(
        None,
        "退出登录",
        "退出后需要重新登录。",
        kind="question",
        confirm_text="退出登录",
        cancel_text="取消",
        danger=True,
        width=420,
    )
    try:
        assert dialog.confirm_button.text() == "退出登录"
        assert dialog.cancel_button is not None and dialog.cancel_button.text() == "取消"
        dialog.cancel_button.click()
        assert dialog.result() == int(dialog.DialogCode.Rejected)

        error_dialog = MessageBox(
            None, "出现了一点问题", "操作失败", kind="error", detail="Traceback: boom"
        )
        try:
            assert error_dialog.detail_edit is not None
            assert error_dialog.copy_button is not None
            error_dialog.copy_button.click()
            clipboard = QApplication.clipboard()
            assert clipboard is not None and clipboard.text() == "Traceback: boom"
            assert error_dialog.copy_button.text() == "已复制"
            error_dialog.confirm_button.click()
            assert error_dialog.result() == int(error_dialog.DialogCode.Accepted)
        finally:
            error_dialog.deleteLater()
    finally:
        dialog.deleteLater()


def test_toast_overlay_creates_and_clears(qapp) -> None:
    window = QWidget()
    window.resize(900, 600)
    window.show()
    try:
        toast(window, "success", "同步完成", "已同步 8 个题目集")
        host = getattr(window, "_toast_host", None)
        assert isinstance(host, ToastHost)
        assert len(host._toasts) == 1
        host.clear()
        assert host._toasts == []
    finally:
        window.close()
        window.deleteLater()


def test_onboarding_navigation(qapp) -> None:
    parent = QWidget()
    parent.resize(1400, 900)
    dialog = OnboardingDialog(parent, version="9.9.9")
    finished: list[bool] = []
    dialog.completed.connect(lambda: finished.append(True))
    try:
        assert len(STEPS) == 4
        assert dialog.stack.count() == 4
        assert dialog.next_button.text() == "下一步"
        assert dialog.back_button.isHidden() is True
        dialog._next()
        assert dialog._index == 1
        assert dialog.back_button.isHidden() is False
        dialog._next()
        dialog._next()
        assert dialog._index == 3
        assert dialog.next_button.text() == "开始使用"
        dialog._back()
        assert dialog._index == 2
        dialog._finish()
        assert finished == [True]
        # Finishing twice must not emit twice.
        dialog._finish()
        assert finished == [True]
    finally:
        dialog.deleteLater()
        parent.deleteLater()


def test_statement_view_message_state(qapp) -> None:
    view = StatementView()
    try:
        calls: list[str] = []
        view.show_message("还没有题目", "同步后显示题面", icon="layers", action_text="立即同步",
                          on_action=lambda: calls.append("go"))
        assert view.stack.currentWidget() is view.empty
        assert view.empty.action is not None
        view.empty.action.click()
        assert calls == ["go"]
    finally:
        view.deleteLater()


def test_exception_hooks_forward_summary_and_detail(qapp) -> None:
    received: list[tuple[str, str]] = []
    bridge = errors.install_exception_hooks(lambda summary, detail: received.append((summary, detail)))
    try:
        try:
            raise ValueError("boom")
        except ValueError:
            sys.excepthook(*sys.exc_info())
        qapp.processEvents()
        assert received and "ValueError: boom" in received[0][0]
        assert "ValueError: boom" in received[0][1]
        assert errors.hooks_installed() is True
        summary, detail = errors.describe_exception(KeyError, KeyError("missing"), None)
        assert summary == "KeyError: 'missing'"
        assert "KeyError" in detail
    finally:
        errors.uninstall_exception_hooks()
        bridge.deleteLater()
    assert errors.hooks_installed() is False


def test_topbar_caption_buttons_react_to_single_click(qapp) -> None:
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest

    from app.ui.main_window import TopBar, WindowButton
    from app.ui.theme.theme_manager import ThemeManager

    ThemeManager.apply("LIGHT")

    class ProbeTopBar(TopBar):
        def __init__(self) -> None:
            super().__init__()
            self.drag_presses = 0
            self.drag_doubles = 0

        def mousePressEvent(self, event) -> None:  # noqa: N802
            self.drag_presses += 1
            event.accept()

        def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
            self.drag_doubles += 1
            event.accept()

    bar = ProbeTopBar()
    bar.resize(1200, 56)
    bar.show()
    try:
        hits = {"min": 0, "max": 0, "close": 0}
        bar.minimize_requested.connect(lambda: hits.__setitem__("min", hits["min"] + 1))
        bar.maximize_requested.connect(lambda: hits.__setitem__("max", hits["max"] + 1))
        bar.close_requested.connect(lambda: hits.__setitem__("close", hits["close"] + 1))
        buttons = {button.kind: button for button in bar.findChildren(WindowButton)}
        assert set(buttons) == {"min", "max", "close"}

        for kind in ("min", "max", "close"):
            QTest.mouseClick(buttons[kind], Qt.MouseButton.LeftButton)
            qapp.processEvents()
            assert hits[kind] == 1, f"{kind} 按钮单击未生效"
            # A double click must not fire the action twice (or toggle twice).
            QTest.mouseDClick(buttons[kind], Qt.MouseButton.LeftButton)
            qapp.processEvents()
            assert hits[kind] == 1, f"{kind} 按钮双击被重复触发"
        # Caption button presses must never bubble to TopBar (that started a move loop).
        assert bar.drag_presses == 0 and bar.drag_doubles == 0

        sync_hits: list[int] = []
        bar.sync_clicked.connect(lambda: sync_hits.append(1))
        QTest.mouseClick(bar.sync_pill, Qt.MouseButton.LeftButton)
        qapp.processEvents()
        assert sync_hits == [1]

        theme_hits: list[int] = []
        bar.theme_toggled.connect(lambda: theme_hits.append(1))
        QTest.mouseClick(bar.theme_button, Qt.MouseButton.LeftButton)
        qapp.processEvents()
        assert theme_hits == [1]

        # The brand area still bubbles to TopBar so dragging the window keeps working.
        QTest.mouseClick(bar.brand_name, Qt.MouseButton.LeftButton)
        qapp.processEvents()
        assert bar.drag_presses == 1
    finally:
        bar.close()
        bar.deleteLater()


def test_topbar_caption_buttons_react_to_single_click(qapp) -> None:
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest

    from app.ui.main_window import TopBar, WindowButton
    from app.ui.theme.theme_manager import ThemeManager

    ThemeManager.apply("LIGHT")

    class ProbeTopBar(TopBar):
        def __init__(self) -> None:
            super().__init__()
            self.drag_presses = 0
            self.drag_doubles = 0

        def mousePressEvent(self, event) -> None:  # noqa: N802
            self.drag_presses += 1
            event.accept()

        def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
            self.drag_doubles += 1
            event.accept()

    bar = ProbeTopBar()
    bar.resize(1200, 56)
    bar.show()
    try:
        hits = {"min": 0, "max": 0, "close": 0}
        bar.minimize_requested.connect(lambda: hits.__setitem__("min", hits["min"] + 1))
        bar.maximize_requested.connect(lambda: hits.__setitem__("max", hits["max"] + 1))
        bar.close_requested.connect(lambda: hits.__setitem__("close", hits["close"] + 1))
        buttons = {button.kind: button for button in bar.findChildren(WindowButton)}
        assert set(buttons) == {"min", "max", "close"}

        for kind in ("min", "max", "close"):
            QTest.mouseClick(buttons[kind], Qt.MouseButton.LeftButton)
            qapp.processEvents()
            assert hits[kind] == 1, f"{kind} 按钮单击未生效"
            # A double click must not fire the action twice (or toggle twice).
            QTest.mouseDClick(buttons[kind], Qt.MouseButton.LeftButton)
            qapp.processEvents()
            assert hits[kind] == 1, f"{kind} 按钮双击被重复触发"
        # Caption button presses must never bubble to TopBar (that started a move loop).
        assert bar.drag_presses == 0 and bar.drag_doubles == 0

        sync_hits: list[int] = []
        bar.sync_clicked.connect(lambda: sync_hits.append(1))
        QTest.mouseClick(bar.sync_pill, Qt.MouseButton.LeftButton)
        qapp.processEvents()
        assert sync_hits == [1]

        theme_hits: list[int] = []
        bar.theme_toggled.connect(lambda: theme_hits.append(1))
        QTest.mouseClick(bar.theme_button, Qt.MouseButton.LeftButton)
        qapp.processEvents()
        assert theme_hits == [1]

        # The brand area still bubbles to TopBar so dragging the window keeps working.
        QTest.mouseClick(bar.brand_name, Qt.MouseButton.LeftButton)
        qapp.processEvents()
        assert bar.drag_presses == 1
    finally:
        bar.close()
        bar.deleteLater()
