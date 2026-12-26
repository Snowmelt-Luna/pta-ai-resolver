"""SQLite persistence for problem sets, problems, answers, submissions and logs."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from app.infra.config import data_dir

SCHEMA = """
CREATE TABLE IF NOT EXISTS problem_sets (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '',
    exam_id TEXT,
    course TEXT,
    end_at TEXT,
    cached_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS problems (
    id TEXT PRIMARY KEY,
    problem_set_id TEXT NOT NULL,
    problem_type TEXT NOT NULL,
    order_index INTEGER NOT NULL DEFAULT 0,
    title TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    config_json TEXT NOT NULL DEFAULT '{}',
    samples_json TEXT NOT NULL DEFAULT '[]',
    score REAL NOT NULL DEFAULT 0,
    starred INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_problems_set ON problems(problem_set_id, problem_type);

CREATE TABLE IF NOT EXISTS answers (
    problem_id TEXT PRIMARY KEY,
    payload_json TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'AI',
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS submissions (
    id TEXT PRIMARY KEY,
    exam_id TEXT NOT NULL,
    problem_set_problem_id TEXT,
    problem_type TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT '',
    score REAL,
    detail_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_submissions_exam ON submissions(exam_id, created_at);
CREATE INDEX IF NOT EXISTS idx_submissions_problem ON submissions(problem_set_problem_id, created_at);

CREATE TABLE IF NOT EXISTS custom_tests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    problem_id TEXT NOT NULL,
    input TEXT NOT NULL DEFAULT '',
    output TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_custom_tests_problem ON custom_tests(problem_id);

CREATE TABLE IF NOT EXISTS event_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    level TEXT NOT NULL,
    message TEXT NOT NULL,
    context_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


def db_path() -> Path:
    return data_dir() / "resolver.db"


def _migrate(conn: sqlite3.Connection) -> None:
    """Add columns introduced after the initial release without losing cached data."""
    columns = {row[1] for row in conn.execute("PRAGMA table_info(problems)")}
    if "score" not in columns:
        conn.execute("ALTER TABLE problems ADD COLUMN score REAL NOT NULL DEFAULT 0")
    if "starred" not in columns:
        conn.execute("ALTER TABLE problems ADD COLUMN starred INTEGER NOT NULL DEFAULT 0")


def init_db(path: Path | None = None) -> Path:
    target = path or db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(target) as conn:
        conn.executescript(SCHEMA)
        _migrate(conn)
    return target


@contextmanager
def connect(path: Path | None = None) -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(path or db_path())
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    # Ensure schema exists on first use in any clean environment (idempotent).
    conn.executescript(SCHEMA)
    _migrate(conn)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
