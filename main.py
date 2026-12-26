"""Application entry point."""

from __future__ import annotations

import sys
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QFont, QIcon
from PyQt6.QtWidgets import QApplication

from app import __version__
from app.infra.logger import logger
from app.ui.main_window import MainWindow


def resource_path(name: str) -> Path:
    """Resolve bundled resources both in source checkout and PyInstaller onefile."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / "app" / "resources" / name


def _excepthook(exc_type, exc, tb) -> None:
    logger.exception("未捕获异常", exc_info=(exc_type, exc, tb))


def main() -> int:
    sys.excepthook = _excepthook
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication(sys.argv)
    app.setFont(QFont("Microsoft YaHei UI", 10))
    app.setApplicationName("PTA AI Resolver")
    app.setApplicationVersion(__version__)
    app.setOrganizationName("PTA AI Resolver")
    icon = QIcon(str(resource_path("app.png")))
    app.setWindowIcon(icon)

    logger.info("启动 PTA AI Resolver v%s", __version__)
    window = MainWindow()
    window.setWindowIcon(icon)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
