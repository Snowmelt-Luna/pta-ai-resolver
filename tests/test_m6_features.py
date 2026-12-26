"""Tests for multi-select filters, stars, custom tests, status classification and languages."""

from __future__ import annotations

import json

from app.core.pta.client import PtaClient
from app.core.pta.models import Problem, ProblemType, Sample
from app.core.pta.status import ProblemInfo, classify, filter_problems
from app.infra.config import Settings


def _db(tmp_path, monkeypatch):
    import app.infra.db as db_module
    monkeypatch.setattr(db_module, "db_path", lambda: tmp_path / "t.db")
    db_module.init_db(tmp_path / "t.db")


def test_score_starred_and_custom_tests(tmp_path, monkeypatch) -> None:
    _db(tmp_path, monkeypatch)
    p = Problem(id="p-1", problem_set_id="ps", problem_type=ProblemType.PROGRAMMING,
                title="测试题", score=10.0)
    PtaClient.cache_problems([p])
    PtaClient.set_starred("p-1", True)
    PtaClient.add_custom_test("p-1", "1 2\n", "3\n")
    loaded = PtaClient.load_cached_problems("ps")
    assert len(loaded) == 1 and loaded[0].score == 10.0 and loaded[0].starred is True
    assert PtaClient.get_custom_tests("p-1") == [Sample(input="1 2\n", output="3\n")]
    rows = PtaClient.custom_test_rows("p-1")
    PtaClient.delete_custom_test(rows[0]["id"])
    assert PtaClient.get_custom_tests("p-1") == []


def test_status_classification_and_filters() -> None:
    p1 = Problem(id="p1", problem_set_id="ps", problem_type=ProblemType.PROGRAMMING, score=10)
    p2 = Problem(id="p2", problem_set_id="ps", problem_type=ProblemType.PROGRAMMING, score=10)
    p3 = Problem(id="p3", problem_set_id="ps", problem_type=ProblemType.PROGRAMMING, score=10)
    p4 = Problem(id="p4", problem_set_id="ps", problem_type=ProblemType.PROGRAMMING, score=10, starred=True)
    info = {
        "p1": ProblemInfo(last_status="ACCEPTED", last_score=10.0, submit_count=1),
        "p2": ProblemInfo(last_status="ACCEPTED", last_score=4.0, submit_count=2, ever_failed=True),
        "p3": ProblemInfo(last_status="WRONG_ANSWER", last_score=0.0, submit_count=1, ever_failed=True),
    }
    assert classify(p1, info.get("p1")) == "accepted"
    assert classify(p2, info.get("p2")) == "not_full"
    assert classify(p3, info.get("p3")) == "not_full"
    assert classify(p4, info.get("p4")) == "unattempted"
    problems = [p1, p2, p3, p4]
    assert [p.id for p in filter_problems(problems, info, "unattempted")] == ["p4"]
    assert [p.id for p in filter_problems(problems, info, "accepted")] == ["p1"]
    assert [p.id for p in filter_problems(problems, info, "not_full")] == ["p2", "p3"]
    assert [p.id for p in filter_problems(problems, info, "not_accepted")] == ["p3"]
    assert [p.id for p in filter_problems(problems, info, "wrong_book")] == ["p3"]
    assert [p.id for p in filter_problems(problems, info, "starred")] == ["p4"]


def test_migration_adds_columns(tmp_path, monkeypatch) -> None:
    import sqlite3
    import app.infra.db as db_module
    target = tmp_path / "legacy.db"
    with sqlite3.connect(target) as conn:
        conn.execute(
            "CREATE TABLE problems (id TEXT PRIMARY KEY, problem_set_id TEXT, problem_type TEXT, "
            "order_index INTEGER, title TEXT, content TEXT, config_json TEXT, samples_json TEXT)"
        )
    monkeypatch.setattr(db_module, "db_path", lambda: target)
    with db_module.connect(target) as conn:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(problems)")}
    assert {"score", "starred"} <= cols
