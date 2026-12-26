"""Core infrastructure tests: settings, DPAPI, SQLite schema, theme manager."""

from __future__ import annotations

import sqlite3

from app.infra.config import API_PRESETS, Settings
from app.infra.db import SCHEMA_VERSION, init_db
from app.infra.secure_store import SecretStore
from app.ui.theme.theme_manager import ThemeManager


def test_settings_defaults_and_presets() -> None:
    settings = Settings()
    assert settings.theme == "AUTO"
    assert settings.solver.ai_concurrency == 3
    assert settings.solver.max_fix_rounds == 3
    assert settings.solver.debug_timeout_sec == 25.0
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
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        version = conn.execute("SELECT value FROM kv WHERE key='schema_version'").fetchone()[0]
    assert {"problem_sets", "problems", "submissions", "debug_runs", "drafts", "kv"} <= tables
    assert int(version) == SCHEMA_VERSION


def test_legacy_database_is_rebuilt(tmp_path) -> None:
    """A pre-rewrite database (problems without label, answers table) migrates cleanly."""
    target = tmp_path / "legacy.db"
    with sqlite3.connect(target) as conn:
        conn.execute(
            "CREATE TABLE problems (id TEXT PRIMARY KEY, problem_set_id TEXT, problem_type TEXT, "
            "order_index INTEGER, title TEXT, content TEXT, config_json TEXT, samples_json TEXT)"
        )
        conn.execute("CREATE TABLE answers (problem_id TEXT PRIMARY KEY, payload_json TEXT)")
        conn.execute("CREATE TABLE submissions (id TEXT PRIMARY KEY, exam_id TEXT, "
                     "problem_set_problem_id TEXT, problem_type TEXT, status TEXT, score REAL)")
    init_db(target)
    with sqlite3.connect(target) as conn:
        problem_cols = {row[1] for row in conn.execute("PRAGMA table_info(problems)")}
        submission_cols = {row[1] for row in conn.execute("PRAGMA table_info(submissions)")}
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"label", "problem_status", "time_limit_ms", "samples_json"} <= problem_cols
    assert {"problem_set_id", "compiler", "submitted_at"} <= submission_cols
    assert "answers" not in tables
