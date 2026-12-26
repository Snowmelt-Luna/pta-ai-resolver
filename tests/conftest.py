"""pytest configuration: shared OpenGL attribute, isolated database and settings per test."""

from __future__ import annotations

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)


@pytest.fixture(autouse=True)
def _isolate_user_data(tmp_path, monkeypatch):
    """Never let tests read or write the real user database / config."""
    import app.infra.config as config_module
    import app.infra.db as db_module

    data_root = tmp_path / "appdata"
    data_root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(config_module, "data_dir", lambda: data_root)
    monkeypatch.setattr(db_module, "db_path", lambda: data_root / "resolver.db")
    yield
