"""pytest configuration: shared OpenGL attribute, isolated database/config/log per test."""

from __future__ import annotations

import os
import tempfile

# Must be set before any app module is imported: app.infra.logger binds its file
# handler at import time. Without this, test runs pollute the user's real app.log.
os.environ.setdefault("PTA_RESOLVER_DATA_DIR", os.path.join(tempfile.gettempdir(), "pta-resolver-pytest"))
os.environ["QT_QPA_PLATFORM"] = os.environ.get("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


@pytest.fixture(autouse=True)
def _isolate_user_data(tmp_path, monkeypatch):
    """Never let tests read or write the real user database / config / log."""
    import app.infra.config as config_module
    import app.infra.db as db_module
    import app.infra.logger as logger_module

    data_root = tmp_path / "appdata"
    data_root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PTA_RESOLVER_DATA_DIR", str(data_root))
    monkeypatch.setattr(config_module, "data_dir", lambda: data_root)
    monkeypatch.setattr(db_module, "db_path", lambda: data_root / "resolver.db")
    logger_module.configure_logger(data_root)
    yield
