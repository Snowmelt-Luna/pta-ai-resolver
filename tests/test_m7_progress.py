"""Tests for the shared per-problem-set progress aggregation and change broadcast."""

from __future__ import annotations

from types import SimpleNamespace

from app.core.events import bus
from app.core.pta.client import PtaClient
from app.core.pta.models import Problem, ProblemType
from app.core.pta.progress import load_set_progress, overall_progress, progress_for
from app.core.pta.status import ProblemInfo, load_problem_info_map
from app.core.pta.submitter import Submitter
from app.infra.config import Settings
from app.infra.db import connect


def _seed(tmp_path, monkeypatch):
    import app.infra.db as db_module

    monkeypatch.setattr(db_module, "db_path", lambda: tmp_path / "t.db")
    db_module.init_db(tmp_path / "t.db")
    with db_module.connect(tmp_path / "t.db") as conn:
        conn.execute("INSERT INTO problem_sets (id, title, exam_id) VALUES ('ps1', '分支结构', 'ex1')")
        conn.execute("INSERT INTO problem_sets (id, title, exam_id) VALUES ('ps2', '循环结构', 'ex2')")
    PtaClient.cache_problems([
        Problem(id="a1", problem_set_id="ps1", problem_type=ProblemType.PROGRAMMING, title="A", score=10),
        Problem(id="a2", problem_set_id="ps1", problem_type=ProblemType.PROGRAMMING, title="B", score=10),
        Problem(id="a3", problem_set_id="ps1", problem_type=ProblemType.PROGRAMMING, title="C", score=10),
        Problem(id="b1", problem_set_id="ps2", problem_type=ProblemType.PROGRAMMING, title="D", score=20),
    ])
    return db_module


def test_progress_aggregates_latest_submission_per_problem(tmp_path, monkeypatch) -> None:
    db_module = _seed(tmp_path, monkeypatch)
    with db_module.connect(tmp_path / "t.db") as conn:
        conn.executemany(
            "INSERT INTO submissions (id, exam_id, problem_set_problem_id, problem_type, status, score) "
            "VALUES (?, 'ex1', ?, 'PROGRAMMING', ?, ?)",
            [
                ("s1", "a1", "WRONG_ANSWER", 0.0),
                ("s2", "a1", "ACCEPTED", 10.0),   # latest for a1 wins
                ("s3", "a2", "PARTIAL_SOLVED", 4.0),
            ],
        )
    items = {item.problem_set_id: item for item in load_set_progress(load_problem_info_map())}
    ps1 = items["ps1"]
    assert (ps1.total, ps1.accepted, ps1.attempted, ps1.wrong) == (3, 1, 2, 1)
    assert ps1.earned == 14.0 and ps1.max_score == 30.0
    assert abs(ps1.percent - 1 / 3) < 1e-9
    assert items["ps2"].total == 1 and items["ps2"].accepted == 0

    overall = overall_progress(list(items.values()))
    assert (overall.total, overall.accepted, overall.attempted, overall.wrong) == (4, 1, 2, 1)
    assert progress_for("ps1").accepted == 1


def test_record_submission_and_judge_broadcast_progress(tmp_path, monkeypatch) -> None:
    db_module = _seed(tmp_path, monkeypatch)
    settings = Settings()
    submitter = Submitter(SimpleNamespace(client=None), settings)  # type: ignore[arg-type]
    received: list[int] = []
    bus.progress_changed.connect(lambda: received.append(1))

    try:
        submitter._record_submission("ex1", "sub-1", "a1", ProblemType.PROGRAMMING, "SUBMITTED", {})
        assert len(received) == 1
        with db_module.connect(tmp_path / "t.db") as conn:
            row = conn.execute("SELECT status FROM submissions WHERE id='sub-1'").fetchone()
        assert row["status"] == "SUBMITTED"

        Submitter._record_judge_result("sub-1", {"status": "ACCEPTED", "score": 10.0, "cases": [], "failing": []})
        assert len(received) == 2
        assert progress_for("ps1").accepted == 1
    finally:
        bus.progress_changed.disconnect()


def test_classify_full_score_required() -> None:
    from app.core.pta.status import classify

    problem = Problem(id="p", problem_set_id="ps", problem_type=ProblemType.PROGRAMMING, score=10)
    full = ProblemInfo(last_status="ACCEPTED", last_score=10.0, submit_count=1)
    partial = ProblemInfo(last_status="ACCEPTED", last_score=4.0, submit_count=1)
    assert classify(problem, full) == "accepted"
    assert classify(problem, partial) == "not_full"
