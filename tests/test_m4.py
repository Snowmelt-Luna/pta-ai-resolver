"""M4 tests: payload construction, serial submit, hand-in gate, judge detail."""

from __future__ import annotations

import json

import httpx
import pytest

from app.core.pta.models import Problem, ProblemType
from app.core.pta.session import SessionKeeper
from app.core.pta.submitter import ConfirmationRequired, Submitter
from app.core.solver.loop import SolveResult
from app.infra.config import Settings


def _make_submitter(settings: Settings, requests: list[httpx.Request]):
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "PUT":
            return httpx.Response(200, json={"data": {"success": True}}, request=request)
        if request.url.path.endswith("/exam-submissions"):
            return httpx.Response(200, json={"data": {"id": "sub-123"}}, request=request)
        if "/submissions/" in request.url.path:
            return httpx.Response(
                200,
                json={"data": {"status": "AC", "score": 100, "testcaseJudgeResults": []}},
                request=request,
            )
        return httpx.Response(200, json={"data": {"id": "u-1"}}, request=request)

    keeper = SessionKeeper(settings, secrets=SimpleNamespaceStub())
    keeper.set_cookies({"token": "t"}, persist=False)
    keeper.client.close()
    keeper.client = httpx.Client(
        transport=httpx.MockTransport(handler),
        base_url=settings.pta.base_url,
        trust_env=False,
    )
    return keeper, Submitter(keeper, settings)


class SimpleNamespaceStub:
    def get(self, key, default=""):
        return default

    def set(self, key, value):
        pass

    def delete(self, key):
        pass


def test_objective_upsert_payload() -> None:
    settings = Settings()
    settings.pta.submit_interval_sec = 0.05
    requests: list[httpx.Request] = []
    keeper, submitter = _make_submitter(settings, requests)

    outcome = submitter.submit_objective_batch(
        "ex-1", ProblemType.MULTIPLE_CHOICE, {"p1": {"answer": "B"}, "p2": {"answer": "A"}}
    )
    assert outcome.ok
    body = json.loads(requests[-1].content)
    assert body["problemType"] == "MULTIPLE_CHOICE"
    assert len(body["details"]) == 2
    assert body["details"][0]["multipleChoiceSubmissionDetail"] == {"answer": "B"}
    keeper.client.close()


def test_programming_submit_and_judge_detail() -> None:
    settings = Settings()
    settings.pta.submit_interval_sec = 0.05
    requests: list[httpx.Request] = []
    keeper, submitter = _make_submitter(settings, requests)

    problem = Problem(id="p-9", problem_set_id="ps", problem_type=ProblemType.PROGRAMMING)
    outcome = submitter.submit_programming("ex-1", problem, {"program": "print(1)", "compiler": "PYTHON3"})
    assert outcome.ok and outcome.submission_ids == ["sub-123"]
    body = json.loads(requests[-1].content)
    assert body["details"][0]["programmingSubmissionDetail"] == {
        "program": "print(1)", "compiler": "PYTHON3"
    }

    detail = submitter.get_submission_detail("ex-1", "sub-123")
    assert detail["status"] == "AC" and detail["score"] == 100
    keeper.client.close()


def test_submit_solved_groups_by_type() -> None:
    settings = Settings()
    settings.pta.submit_interval_sec = 0.05
    requests: list[httpx.Request] = []
    keeper, submitter = _make_submitter(settings, requests)

    problems = [
        Problem(id="t1", problem_set_id="ps", problem_type=ProblemType.TRUE_OR_FALSE),
        Problem(id="m1", problem_set_id="ps", problem_type=ProblemType.MULTIPLE_CHOICE),
        Problem(id="p1", problem_set_id="ps", problem_type=ProblemType.PROGRAMMING),
    ]
    results = [
        SolveResult("t1", True, "GENERATED", payload={"answer": "TRUE"}),
        SolveResult("m1", True, "GENERATED", payload={"answer": "B"}),
        SolveResult("p1", True, "AC", payload={"program": "print(1)", "compiler": "PYTHON3"}),
        SolveResult("p2", False, "SAMPLE_FAILED"),
    ]
    outcomes = submitter.submit_solved("ex-1", problems, results)
    assert len(outcomes) == 3 and all(o.ok for o in outcomes)
    posts = [json.loads(r.content) for r in requests if r.method == "POST"]
    assert len(posts) == 3
    types = {p["problemType"] for p in posts}
    assert types == {"TRUE_OR_FALSE", "MULTIPLE_CHOICE", "PROGRAMMING"}
    keeper.client.close()


def test_hand_in_gate() -> None:
    settings = Settings()
    settings.pta.submit_interval_sec = 0.05
    requests: list[httpx.Request] = []
    keeper, submitter = _make_submitter(settings, requests)

    with pytest.raises(ConfirmationRequired):
        submitter.end_exam("ex-1")
    assert not any(r.method == "PUT" for r in requests)

    submitter.end_exam("ex-1", force_confirm=True)
    assert any(r.method == "PUT" and r.url.path.endswith("/end") for r in requests)
    keeper.client.close()
