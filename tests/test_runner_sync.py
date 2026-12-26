"""Tests for the PTA runner (online debug + formal submit) and sync/progress."""

from __future__ import annotations

import json

import httpx
import pytest

from app.core.pta.client import PtaClient
from app.core.pta.models import JudgeCase, JudgeResult, Problem, ProblemSet, ProblemType
from app.core.pta.runner import PtaRunner
from app.core.pta.session import SessionKeeper
from app.core.pta.sync import (
    filter_problems,
    load_all_progress,
    load_progress,
    overall_progress,
    sync_problem_sets,
    sync_problems,
    sync_submissions,
)
from app.infra.config import Settings


class _StubSecrets:
    def get(self, key, default=""):
        return default

    def set(self, key, value):
        pass

    def delete(self, key):
        pass


def _setup(handler):
    settings = Settings()
    keeper = SessionKeeper(settings, secrets=_StubSecrets())
    keeper.set_cookies({"PTASession": "t"}, persist=False)
    keeper.client.close()
    keeper.client = httpx.Client(
        transport=httpx.MockTransport(handler),
        base_url=settings.pta.base_url,
        trust_env=False,
    )
    client = PtaClient(keeper)
    client.min_interval = 0.0
    client.max_retries = 0
    runner = PtaRunner(client, poll_interval=0.0, debug_timeout=1.0, submit_interval=0.0)
    return keeper, client, runner


def _debug_payload(status: str, case: dict | None, compile_ok: bool = True, log: str = "") -> dict:
    cases = {"custom": case} if case else {}
    return {"publicCases": {}, "submission": {
        "id": "sid-1", "status": status, "score": 0.0, "compiler": "PYTHON3",
        "judgeResponseContents": [{"status": status, "programmingJudgeResponseContent": {
            "compilationResult": {"log": log, "success": compile_ok, "error": ""},
            "testcaseJudgeResults": cases,
        }}],
    }}


def test_debug_ac_compares_expected_output(tmp_path, monkeypatch) -> None:
    import app.infra.db as db_module

    monkeypatch.setattr(db_module, "db_path", lambda: tmp_path / "t.db")
    db_module.init_db(tmp_path / "t.db")
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.query.decode() if isinstance(request.url.query, bytes) else str(request.url.query))
        if request.method == "POST":
            body = json.loads(request.content)
            assert body["details"][0]["customTestData"]["content"] == "10\n"
            return httpx.Response(200, json={"submissionId": "sid-1"}, request=request)
        return httpx.Response(200, request=request, json=_debug_payload("NEUTRAL", {
            "result": "NEUTRAL", "stdout": "42\n", "stderr": "", "time": 0.012,
            "memory": 1024, "exitcode": 0,
        }))

    keeper, client, runner = _setup(handler)
    problem = Problem(id="p-1", problem_set_id="ps-1", problem_type=ProblemType.PROGRAMMING)
    ok = runner.debug("ex-1", problem, "print(42)", "10\n", "PYTHON3", expected="42")
    assert ok.ok and ok.status == "AC" and ok.stdout == "42\n"
    assert abs(ok.time_sec - 0.012) < 1e-9
    assert any("custom_test_data_submission=true" in q for q in calls)

    wa = runner.debug("ex-1", problem, "print(42)", "10\n", "PYTHON3", expected="43")
    assert not wa.ok and wa.status == "WA" and "期望输出" in wa.detail
    keeper.client.close()


def test_debug_compile_error_returns_log(tmp_path, monkeypatch) -> None:
    import app.infra.db as db_module

    monkeypatch.setattr(db_module, "db_path", lambda: tmp_path / "t.db")
    db_module.init_db(tmp_path / "t.db")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"submissionId": "sid-1"}, request=request)
        return httpx.Response(200, request=request,
                              json=_debug_payload("COMPILE_ERROR", None, compile_ok=False,
                                                  log="a.c:1: error: expected ';'"))

    keeper, client, runner = _setup(handler)
    problem = Problem(id="p-1", problem_set_id="ps-1", problem_type=ProblemType.PROGRAMMING)
    out = runner.debug("ex-1", problem, "int main(", "1\n", "GCC", expected="1")
    assert not out.ok and out.status == "COMPILE_ERROR"
    assert "expected ';'" in out.compile_log
    keeper.client.close()


def test_debug_samples_stops_after_compile_error(tmp_path, monkeypatch) -> None:
    import app.infra.db as db_module

    monkeypatch.setattr(db_module, "db_path", lambda: tmp_path / "t.db")
    db_module.init_db(tmp_path / "t.db")
    posts = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            posts["n"] += 1
            return httpx.Response(200, json={"submissionId": "sid-1"}, request=request)
        return httpx.Response(200, request=request,
                              json=_debug_payload("COMPILE_ERROR", None, compile_ok=False, log="err"))

    keeper, client, runner = _setup(handler)
    problem = Problem(id="p-1", problem_set_id="ps-1", problem_type=ProblemType.PROGRAMMING,
                      samples=[{"input": "1", "output": "1"}, {"input": "2", "output": "2"}])
    outcomes = runner.debug_samples("ex-1", problem, "bad", "GCC")
    assert len(outcomes) == 1 and posts["n"] == 1
    keeper.client.close()


def test_formal_submit_records_submission_and_updates_status(tmp_path, monkeypatch) -> None:
    import app.infra.db as db_module

    monkeypatch.setattr(db_module, "db_path", lambda: tmp_path / "t.db")
    db_module.init_db(tmp_path / "t.db")
    with db_module.connect(tmp_path / "t.db") as conn:
        conn.execute("INSERT INTO problem_sets (id, title, exam_id) VALUES ('ps-1', 's', 'ex-1')")
    from app.core.pta.client import ProblemStore

    ProblemStore.save_problems([Problem(id="p-1", problem_set_id="ps-1",
                                        problem_type=ProblemType.PROGRAMMING, title="A")])

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            body = json.loads(request.content)
            assert "customTestData" not in body["details"][0]
            return httpx.Response(200, json={"submissionId": "sub-9"}, request=request)
        return httpx.Response(200, request=request, json={
            "publicCases": {}, "submission": {
                "id": "sub-9", "status": "ACCEPTED", "score": 10.0, "compiler": "GCC",
                "judgeResponseContents": [{"status": "ACCEPTED", "programmingJudgeResponseContent": {
                    "compilationResult": {"success": True, "log": "", "error": ""},
                    "testcaseJudgeResults": {"0": {"result": "ACCEPTED", "testcaseScore": 10}},
                }}],
            }})

    keeper, client, runner = _setup(handler)
    problem = Problem(id="p-1", problem_set_id="ps-1", problem_type=ProblemType.PROGRAMMING)
    sid, result = runner.submit("ex-1", problem, "print(1)", "GCC")
    assert sid == "sub-9" and result is not None and result.status == "ACCEPTED"
    with db_module.connect(tmp_path / "t.db") as conn:
        row = conn.execute("SELECT status, score, problem_set_id FROM submissions WHERE id='sub-9'").fetchone()
    assert row["status"] == "ACCEPTED" and row["score"] == 10.0 and row["problem_set_id"] == "ps-1"
    assert ProblemStore.load_problems("ps-1")[0].problem_status == "PROBLEM_ACCEPTED"
    keeper.client.close()


def test_status_mapping_helpers() -> None:
    assert PtaRunner._map_status("TIME_LIMIT_EXCEEDED", "") == "TLE"
    assert PtaRunner._map_status("MEMORY_LIMIT_EXCEEDED", "") == "MLE"
    assert PtaRunner._map_status("SEGMENTATION_FAULT", "") == "RE"
    assert PtaRunner._map_status("PRESENTATION_ERROR", "") == "WA"


# ------------------------------------------------------------------- sync
def test_sync_problem_sets_and_problems_and_progress(tmp_path, monkeypatch) -> None:
    import app.infra.db as db_module

    monkeypatch.setattr(db_module, "db_path", lambda: tmp_path / "t.db")
    db_module.init_db(tmp_path / "t.db")

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/problem-sets":
            return httpx.Response(200, json={
                "problemSets": [{"id": "ps-1", "name": "循环结构", "type": "EXERCISE", "status": "PROCESSING"}],
                "examIdByProblemSetId": {"ps-1": "ex-1"},
            }, request=request)
        if path.endswith("/exams"):
            return httpx.Response(200, json={
                "exam": {"id": "ex-1", "status": "PROCESSING", "ended": False},
                "problemSet": {"name": "循环结构", "problemSetConfig": {
                    "compilers": ["GCC", "GXX", "PYTHON3"], "enableCustomTestData": True}},
                "status": "PROCESSING", "permission": {"permission": 0},
            }, request=request)
        if path.endswith("/problem-summaries"):
            return httpx.Response(200, json={"summaries": {"PROGRAMMING": {"total": 3, "totalScore": 30}}},
                                  request=request)
        if path.endswith("/exam-problems"):
            return httpx.Response(200, json={
                "examLabelByProblemSetProblemId": {"p-1": "7-1", "p-2": "7-2", "p-3": "7-3"},
                "problemSetProblems": [
                    {"id": "p-1", "type": "PROGRAMMING", "title": "A", "score": 10, "content": "c"},
                    {"id": "p-2", "type": "PROGRAMMING", "title": "B", "score": 10, "content": "c"},
                    {"id": "p-3", "type": "PROGRAMMING", "title": "C", "score": 10, "content": "c"},
                ],
            }, request=request)
        if path.endswith("/exam-problem-status"):
            return httpx.Response(200, json={"problemStatus": [
                {"id": "p-1", "problemSubmissionStatus": "PROBLEM_ACCEPTED"},
                {"id": "p-2", "problemSubmissionStatus": "PROBLEM_WRONG_ANSWER"},
                {"id": "p-3", "problemSubmissionStatus": "PROBLEM_NO_ANSWER"},
            ]}, request=request)
        if path.endswith("/submissions"):
            return httpx.Response(200, json={"submissions": [{
                "id": "s-1", "problemSetProblemId": "p-1", "problemType": "PROGRAMMING",
                "status": "ACCEPTED", "score": 10.0, "compiler": "GCC",
                "submitAt": "2026-12-26T09:00:00Z",
            }], "hasBefore": False}, request=request)
        return httpx.Response(404, json={}, request=request)

    keeper, client, _runner = _setup(handler)
    sets = sync_problem_sets(client)
    assert len(sets) == 1 and sets[0].compilers == ["PYTHON3", "GXX", "GCC"]
    assert sets[0].total_problems == 3 and sets[0].exam_id == "ex-1"

    problems = sync_problems(client, "ps-1")
    assert len(problems) == 3 and problems[0].label == "7-1"
    assert {p.problem_status for p in problems} == {
        "PROBLEM_ACCEPTED", "PROBLEM_WRONG_ANSWER", "PROBLEM_NO_ANSWER"
    }

    assert sync_submissions(client, "ps-1", "u-1") == 1
    progress = load_progress("ps-1")
    assert (progress.total, progress.accepted, progress.wrong, progress.unanswered) == (3, 1, 1, 1)
    assert abs(progress.percent - 1 / 3) < 1e-9

    overall = overall_progress(load_all_progress())
    assert (overall.total, overall.accepted) == (3, 1)

    assert [p.id for p in filter_problems(problems, "accepted")] == ["p-1"]
    assert [p.id for p in filter_problems(problems, "wrong")] == ["p-2"]
    assert [p.id for p in filter_problems(problems, "unanswered")] == ["p-3"]
    assert [p.id for p in filter_problems(problems, "all", "7-2")] == ["p-2"]
    keeper.client.close()


def test_sync_tolerates_single_set_failure(tmp_path, monkeypatch) -> None:
    import app.infra.db as db_module

    monkeypatch.setattr(db_module, "db_path", lambda: tmp_path / "t.db")
    db_module.init_db(tmp_path / "t.db")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/problem-sets":
            return httpx.Response(200, json={
                "problemSets": [{"id": "ps-bad", "name": "bad", "status": "PROCESSING"}],
                "examIdByProblemSetId": {},
            }, request=request)
        return httpx.Response(403, json={"error": {"code": "PERMISSION_DENIED"}}, request=request)

    keeper, client, _runner = _setup(handler)
    sets = sync_problem_sets(client)
    assert len(sets) == 1  # still listed even though metadata failed
    keeper.client.close()
