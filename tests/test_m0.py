"""M0 smoke tests: settings, DPAPI, SQLite schema, Fluent window."""

from __future__ import annotations

import sqlite3

from app.infra.config import API_PRESETS, Settings
from app.infra.db import init_db
from app.infra.secure_store import SecretStore
from app.ui.theme.theme_manager import ThemeManager


def test_settings_defaults_and_presets() -> None:
    settings = Settings()
    assert settings.theme == "AUTO"
    assert settings.solver.ai_concurrency == 3
    assert settings.automation.mode == "semi"
    for name, preset in API_PRESETS.items():
        settings.apply_preset(name)
        assert settings.api.preset == name
        assert settings.api.base_url == preset["base_url"]
        assert settings.api.model == preset["model"]


def test_settings_model_validation() -> None:
    s = Settings.model_validate({"theme": "dark", "solver": {"ai_concurrency": 5}})
    assert s.theme == "DARK"
    assert s.solver.ai_concurrency == 5


def test_theme_manager() -> None:
    assert ThemeManager.apply("DARK").value == "Dark"
    assert ThemeManager.current_mode() == "DARK"
    ThemeManager.apply("AUTO")


def test_dpapi_roundtrip(tmp_path) -> None:
    store = SecretStore(tmp_path / "secrets.bin")
    store.set("api_key", "sk-test-中文-123")
    assert store.get("api_key") == "sk-test-中文-123"
    assert "sk-test" not in (tmp_path / "secrets.bin").read_bytes().decode("latin-1")
    store.delete("api_key")
    assert store.get("api_key") == ""


def test_db_schema(tmp_path) -> None:
    path = init_db(tmp_path / "test.db")
    assert path.exists()
    with sqlite3.connect(path) as conn:
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    assert {"problem_sets", "problems", "answers", "submissions", "event_logs"} <= tables


def test_main_window(qtbot) -> None:
    from app.ui.main_window import MainWindow

    window = MainWindow(Settings())
    qtbot.addWidget(window)
    window.show()
    assert window.windowTitle() == "PTA AI Resolver"
    assert window.settings_interface is not None
