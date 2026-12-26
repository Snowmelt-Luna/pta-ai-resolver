"""Application entry point."""

from __future__ import annotations

import sys
import traceback
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication

from app import __version__
from app.infra.errors import install_exception_hooks
from app.infra.logger import logger
from app.ui.main_window import MainWindow
from app.ui.theme.fonts import app_font, load_ui_fonts
from app.ui.widgets.message_box import show_fatal_error


def resource_path(name: str) -> Path:
    """Resolve bundled resources both in source checkout and PyInstaller onefile."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / "app" / "resources" / name


def main() -> int:
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication(sys.argv)
    load_ui_fonts()
    app.setFont(app_font(10))
    app.setApplicationName("PTA AI Resolver")
    app.setApplicationVersion(__version__)
    app.setOrganizationName("PTA AI Resolver")
    icon = QIcon(str(resource_path("app.png")))
    app.setWindowIcon(icon)

    logger.info("启动 PTA AI Resolver v%s", __version__)
    try:
        window = MainWindow()
        window.setWindowIcon(icon)
    except Exception:  # noqa: BLE001 - surface a readable startup failure instead of a silent exit
        detail = traceback.format_exc()
        logger.error("主窗口初始化失败\n%s", detail)
        show_fatal_error("启动失败", "应用初始化时遇到错误，无法继续运行。请查看日志或复制错误信息反馈。", detail)
        return 1

    install_exception_hooks(window._on_unhandled_error)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
