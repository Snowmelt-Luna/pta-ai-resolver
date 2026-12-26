"""SQLite persistence for problem sets, problems, status, submissions and debug runs.

Schema is aligned with PTA's real API fields (label, problem_status, compiler,
time/memory limits).  ``connect()`` is idempotent and auto-migrates older
databases by rebuilding tables whose shape changed.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from app.infra.config import data_dir

SCHEMA_VERSION = 3

SCHEMA = """
CREATE TABLE IF NOT EXISTS problem_sets (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL DEFAULT '',
    exam_id TEXT,
    kind TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT '',
    time_type TEXT NOT NULL DEFAULT '',
    start_at TEXT,
    end_at TEXT,
    organization TEXT NOT NULL DEFAULT '',
    owner TEXT NOT NULL DEFAULT '',
    scoring_rule TEXT NOT NULL DEFAULT '',
    permission INTEGER NOT NULL DEFAULT 0,
    compilers_json TEXT NOT NULL DEFAULT '[]',
    enable_custom_test INTEGER NOT NULL DEFAULT 1,
    total_problems INTEGER NOT NULL DEFAULT 0,
    total_score REAL NOT NULL DEFAULT 0,
    exam_ended INTEGER NOT NULL DEFAULT 0,
    manageable INTEGER NOT NULL DEFAULT 0,
    cached_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS problems (
    id TEXT PRIMARY KEY,
    problem_set_id TEXT NOT NULL,
    problem_type TEXT NOT NULL DEFAULT 'PROGRAMMING',
    label TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    score REAL NOT NULL DEFAULT 0,
    difficulty INTEGER NOT NULL DEFAULT 0,
    accept_count INTEGER NOT NULL DEFAULT 0,
    submit_count INTEGER NOT NULL DEFAULT 0,
    order_index INTEGER NOT NULL DEFAULT 0,
    compiler TEXT NOT NULL DEFAULT '',
    problem_status TEXT NOT NULL DEFAULT '',
    samples_json TEXT NOT NULL DEFAULT '[]',
    time_limit_ms INTEGER NOT NULL DEFAULT 0,
    memory_limit_kb INTEGER NOT NULL DEFAULT 0,
    code_size_limit_kb INTEGER NOT NULL DEFAULT 0,
    author TEXT NOT NULL DEFAULT '',
    organization TEXT NOT NULL DEFAULT '',
    starred INTEGER NOT NULL DEFAULT 0,
    cached_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_problems_set ON problems(problem_set_id, order_index);
CREATE INDEX IF NOT EXISTS idx_problems_status ON problems(problem_set_id, problem_status);

CREATE TABLE IF NOT EXISTS submissions (
    id TEXT PRIMARY KEY,
    problem_set_id TEXT NOT NULL DEFAULT '',
    exam_id TEXT NOT NULL DEFAULT '',
    problem_set_problem_id TEXT NOT NULL DEFAULT '',
    problem_type TEXT NOT NULL DEFAULT 'PROGRAMMING',
    status TEXT NOT NULL DEFAULT '',
    score REAL,
    compiler TEXT NOT NULL DEFAULT '',
    time_sec REAL NOT NULL DEFAULT 0,
    memory_bytes INTEGER NOT NULL DEFAULT 0,
    submitted_at TEXT NOT NULL DEFAULT '',
    judged_at TEXT NOT NULL DEFAULT '',
    is_preview INTEGER NOT NULL DEFAULT 0,
    source TEXT NOT NULL DEFAULT 'pta',
    detail_json TEXT NOT NULL DEFAULT '{}',
    synced_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_submissions_problem ON submissions(problem_set_problem_id, submitted_at);
CREATE INDEX IF NOT EXISTS idx_submissions_set ON submissions(problem_set_id, submitted_at);

CREATE TABLE IF NOT EXISTS debug_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    problem_id TEXT NOT NULL,
    problem_set_id TEXT NOT NULL DEFAULT '',
    compiler TEXT NOT NULL DEFAULT '',
    code TEXT NOT NULL DEFAULT '',
    test_input TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT '',
    stdout TEXT NOT NULL DEFAULT '',
    stderr TEXT NOT NULL DEFAULT '',
    compile_log TEXT NOT NULL DEFAULT '',
    time_sec REAL NOT NULL DEFAULT 0,
    memory_bytes INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_debug_runs_problem ON debug_runs(problem_id, created_at);

CREATE TABLE IF NOT EXISTS drafts (
    problem_id TEXT PRIMARY KEY,
    code TEXT NOT NULL DEFAULT '',
    compiler TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS custom_samples (
    problem_id TEXT NOT NULL,
    seq INTEGER NOT NULL DEFAULT 0,
    input TEXT NOT NULL DEFAULT '',
    output TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (problem_id, seq)
);
CREATE INDEX IF NOT EXISTS idx_custom_samples_problem ON custom_samples(problem_id, seq);

CREATE TABLE IF NOT EXISTS kv (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL DEFAULT ''
);
"""

# Tables from the pre-rewrite schema that are no longer used.
_OBSOLETE_TABLES = ("answers", "custom_tests", "event_logs")


def db_path() -> Path:
    return data_dir() / "resolver.db"


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def _migrate(conn: sqlite3.Connection) -> None:
    """Rebuild tables whose shape changed between schema versions."""
    has_kv = bool(_table_columns(conn, "kv"))
    version = 0
    if has_kv:
        row = conn.execute("SELECT value FROM kv WHERE key='schema_version'").fetchone()
        try:
            version = int(row[0]) if row else 0
        except (TypeError, ValueError):
            version = 0
    if version >= SCHEMA_VERSION:
        return

    # Legacy shape checks: drop tables whose columns no longer match the schema.
    if _table_columns(conn, "problems") and "label" not in _table_columns(conn, "problems"):
        conn.execute("DROP TABLE problems")
    if _table_columns(conn, "problem_sets") and "compilers_json" not in _table_columns(conn, "problem_sets"):
        conn.execute("DROP TABLE problem_sets")
    if _table_columns(conn, "submissions") and "problem_set_id" not in _table_columns(conn, "submissions"):
        conn.execute("DROP TABLE submissions")
    for table in _OBSOLETE_TABLES:
        conn.execute(f"DROP TABLE IF EXISTS {table}")

    conn.executescript(SCHEMA)
    conn.execute(
        "INSERT INTO kv (key, value) VALUES ('schema_version', ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (str(SCHEMA_VERSION),),
    )


_SCHEMA_LOCK = threading.Lock()
_SCHEMA_READY: set[str] = set()


def init_db(path: Path | None = None) -> Path:
    target = path or db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(target, timeout=15.0) as conn:
        # WAL + busy_timeout are configured once at initialisation; setting them
        # on every connection needlessly acquires a write lock.
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=15000")
        conn.execute("PRAGMA synchronous=NORMAL")
        _migrate(conn)
        conn.executescript(SCHEMA)
    return target


def _ensure_schema(path: Path) -> None:
    key = str(path.resolve())
    if key in _SCHEMA_READY:
        return
    with _SCHEMA_LOCK:
        if key in _SCHEMA_READY:
            return
        init_db(path)
        _SCHEMA_READY.add(key)


@contextmanager
def connect(path: Path | None = None) -> Iterator[sqlite3.Connection]:
    target = path or db_path()
    _ensure_schema(target)
    conn = sqlite3.connect(target, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=15000")
    conn.execute("PRAGMA synchronous=NORMAL")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_kv(key: str, default: str = "") -> str:
    with connect() as conn:
        row = conn.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
    return str(row["value"]) if row else default


def set_kv(key: str, value: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO kv (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
