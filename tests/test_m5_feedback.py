"""Tests for judge-feedback repair loop and manual code verification."""

from __future__ import annotations

import json

from app.core.feedback_loop import FeedbackLoop
from app.core.pta.models import Problem, ProblemType
from app.core.pta.submitter import Submitter
from app.infra.config import Settings


class _StubSession:
    def __init__(self):
        self.client = None


class _StubSubmitter:
    def __init__(self, judge_status="ACCEPTED"):
        self.judge_status = judge_status
        self.calls = []

    def submit_programming(self, exam_id, problem, payload):
        from app.core.pta.submitter import SubmitOutcome
        self.calls.append(("submit", payload))
        return SubmitOutcome(ProblemType.PROGRAMMING, True, ["sub-x"], "ok")

    def poll_judge(self, exam_id, submission_id, **kwargs):
        return {"status": self.judge_status, "score": 10.0, "failing": []}

    @staticmethod
    def build_judge_feedback(detail):
        return ["PTA 判题失败用例 1 [WRONG_ANSWER]：实际输出='0'"]


def _problem():
    return Problem(
        id="p-1", problem_set_id="ps-1", problem_type=ProblemType.PROGRAMMING,
        title="超速判断", content="输入车速",
        samples=[{"input": "40\n", "output": "Speed: 40 - OK"}],
    )


def test_verify_and_submit_code_security_and_wrong_sample(tmp_path, monkeypatch) -> None:
    import app.infra.db as db_module
    monkeypatch.setattr(db_module, "db_path", lambda: tmp_path / "t.db")
    db_module.init_db(tmp_path / "t.db")

    loop = FeedbackLoop(Settings(), _StubSession(), _StubSubmitter())  # type: ignore[arg-type]
    assert loop.verify_and_submit_code("ex", _problem(), "import os\nos.system('x')").status == "SECURITY"
    assert loop.verify_and_submit_code("ex", _problem(), "print(0)").status == "WA"


def test_verify_and_submit_code_accepted(tmp_path, monkeypatch) -> None:
    import app.infra.db as db_module
    monkeypatch.setattr(db_module, "db_path", lambda: tmp_path / "t.db")
    db_module.init_db(tmp_path / "t.db")

    stub = _StubSubmitter()
    loop = FeedbackLoop(Settings(), _StubSession(), stub)  # type: ignore[arg-type]
    code = "v=int(input())\nprint(f'Speed: {v} - ' + ('Speeding' if v>60 else 'OK'))"
    outcome = loop.verify_and_submit_code("ex", _problem(), code)
    assert outcome.ok and outcome.judge_status == "ACCEPTED" and outcome.score == 10.0
    assert stub.calls[0][1]["program"] == code


def test_latest_failed_submission(tmp_path, monkeypatch) -> None:
    import app.infra.db as db_module
    monkeypatch.setattr(db_module, "db_path", lambda: tmp_path / "t.db")
    db_module.init_db(tmp_path / "t.db")
    with db_module.connect(tmp_path / "t.db") as conn:
        conn.execute(
            "INSERT INTO submissions (id, exam_id, problem_set_problem_id, problem_type, status, score, detail_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("s1", "ex", "p-1", "PROGRAMMING", "WRONG_ANSWER", 0,
             json.dumps({"failing": [{"case": "1", "result": "WRONG_ANSWER", "stdout": "0"}]})),
        )
    loop = FeedbackLoop(Settings(), _StubSession(), _StubSubmitter())  # type: ignore[arg-type]
    failed = loop.latest_failed_submission("p-1")
    assert failed is not None and failed["id"] == "s1" and failed["detail"]["failing"]
