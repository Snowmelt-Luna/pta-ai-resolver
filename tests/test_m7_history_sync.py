"""Tests for syncing official PTA submission history into the local database."""

from __future__ import annotations

import json

import httpx

from app.core.pta.history_sync import (
    _local_timestamp,
    fetch_my_user_id,
    fetch_problem_set_submissions,
    upsert_official_submissions,
)
from app.core.pta.progress import load_set_progress


def _client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler), base_url="https://pintia.cn", trust_env=False)


def test_local_timestamp_converts_utc_to_local() -> None:
    converted = _local_timestamp("2026-12-26T09:03:51Z")
    assert converted.startswith("2026-12-26 1") or converted.startswith("2026-12-26 0")
    assert "T" not in converted


def test_fetch_user_id_and_paged_submissions() -> None:
    pages: list[dict] = [
        {"submissions": [{"id": "s3", "problemSetProblemId": "p1", "status": "ACCEPTED", "score": 10,
                          "problemType": "PROGRAMMING", "submitAt": "2026-12-26T09:00:00Z"}],
         "hasBefore": True},
        {"submissions": [{"id": "s2", "problemSetProblemId": "p1", "status": "WRONG_ANSWER", "score": 0,
                          "problemType": "PROGRAMMING", "submitAt": "2026-12-25T09:00:00Z"}],
         "hasBefore": False},
    ]
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path.endswith("/api/u/current"):
            return httpx.Response(200, json={"user": {"id": "u-1"}}, request=request)
        page = pages.pop(0)
        return httpx.Response(200, json=page, request=request)

    client = _client(handler)
    assert fetch_my_user_id(client, "https://passport.pintia.cn") == "u-1"
    records = fetch_problem_set_submissions(client, "ps-1", "u-1")
    assert [r["id"] for r in records] == ["s3", "s2"]
    assert len(calls) == 3


def test_upsert_merges_into_progress(tmp_path, monkeypatch) -> None:
    import app.infra.db as db_module

    monkeypatch.setattr(db_module, "db_path", lambda: tmp_path / "t.db")
    db_module.init_db(tmp_path / "t.db")
    with db_module.connect(tmp_path / "t.db") as conn:
        conn.execute("INSERT INTO problem_sets (id, title, exam_id) VALUES ('ps-1', '分支结构', 'ex-1')")
        conn.executemany(
            "INSERT INTO problems (id, problem_set_id, problem_type, order_index, title, content, score) "
            "VALUES (?, 'ps-1', 'PROGRAMMING', ?, ?, '', 10)",
            [("p1", 0, "A"), ("p2", 1, "B")],
        )

    official = [
        {"id": "s1", "problemSetProblemId": "p1", "problemType": "PROGRAMMING",
         "status": "ACCEPTED", "score": 10.0, "submitAt": "2026-12-26T09:00:00Z"},
        {"id": "s2", "problemSetProblemId": "p2", "problemType": "PROGRAMMING",
         "status": "PARTIAL_ACCEPTED", "score": 4.0, "submitAt": "2026-12-26T08:00:00Z"},
    ]
    assert upsert_official_submissions("ps-1", "ex-1", official) == 2
    # Re-syncing the same payload must be idempotent.
    assert upsert_official_submissions("ps-1", "ex-1", official) == 2

    progress = {p.problem_set_id: p for p in load_set_progress()}["ps-1"]
    assert (progress.total, progress.accepted, progress.attempted, progress.wrong) == (2, 1, 2, 1)
    with db_module.connect(tmp_path / "t.db") as conn:
        rows = conn.execute("SELECT id, status, score FROM submissions ORDER BY id").fetchall()
    assert [(r["id"], r["status"], r["score"]) for r in rows] == [
        ("s1", "ACCEPTED", 10.0), ("s2", "PARTIAL_ACCEPTED", 4.0)
    ]
