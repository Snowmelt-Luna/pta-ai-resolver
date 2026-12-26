"""Protocol tests against verified PTA API shapes (filter, problemSetProblems, summaries)."""

from __future__ import annotations

import json

import httpx

from app.core.pta.client import PtaClient
from app.core.pta.models import ProblemType
from app.core.pta.session import SessionKeeper
from app.infra.config import Settings


class _StubSecrets:
    def get(self, key, default=""):
        return default

    def set(self, key, value):
        pass

    def delete(self, key):
        pass


def _client(handler):
    settings = Settings()
    keeper = SessionKeeper(settings, secrets=_StubSecrets())
    keeper.set_cookies({"token": "t"}, persist=False)
    keeper.client.close()
    keeper.client = httpx.Client(
        transport=httpx.MockTransport(handler),
        base_url=settings.pta.base_url,
        trust_env=False,
    )
    return keeper, PtaClient(keeper)


def test_list_problem_sets_requires_filter_and_maps_exam_id() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "problemSets": [{"id": "ps-1", "name": "分支结构20261007", "endAt": "2026-12-31T00:11:00"}],
                "examIdByProblemSetId": {"ps-1": "ex-1"},
            },
            request=request,
        )

    keeper, client = _client(handler)
    sets = client.list_problem_sets()
    params = seen[0].url.params
    assert "filter" in params and "endAtAfter" in params["filter"]
    assert params["order_by"] == "END_AT" and params["asc"] == "true"
    assert sets[0]["examId"] == "ex-1" and sets[0]["name"] == "分支结构20261007"
    keeper.client.close()


def test_fetch_exam_problems_uses_summaries_and_problem_set_problems() -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(str(request.url))
        if request.url.path.endswith("/problem-summaries"):
            return httpx.Response(
                200,
                json={"summaries": {"PROGRAMMING": {"total": 1}, "MULTIPLE_CHOICE": {"total": 1}}},
                request=request,
            )
        ptype = request.url.params.get("problem_type")
        if ptype == "PROGRAMMING":
            return httpx.Response(
                200,
                json={"problemSetProblems": [
                    {
                        "id": "2104474233634361469",
                        "content": "两数之和\n输入样例:\n2 3\n输出样例:\n5",
                        "problemConfig": {},
                    }
                ]},
                request=request,
            )
        return httpx.Response(
            200,
            json={"problemSetProblems": [
                {
                    "id": "2099334496411578418",
                    "content": "以下哪个正确？",
                    "problemConfig": {"multipleChoiceConfig": {"choices": ["一", "二", "三", "四"]}},
                }
            ]},
            request=request,
        )

    keeper, client = _client(handler)
    problems = client.fetch_exam_problems("ps-99")
    assert len(problems) == 2
    prog = next(p for p in problems if p.problem_type == ProblemType.PROGRAMMING)
    choice = next(p for p in problems if p.problem_type == ProblemType.MULTIPLE_CHOICE)
    assert prog.id == "2104474233634361469" and len(prog.samples) == 1
    assert "A. 一" in choice.content and "D. 四" in choice.content
    assert any("problem_type=MULTIPLE_CHOICE" in p for p in paths)
    keeper.client.close()


def test_submission_detail_parses_nested_submission() -> None:
    from app.core.pta.submitter import Submitter

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"submission": {
                "status": "ACCEPTED",
                "score": 100,
                "judgeResponseContents": [
                    {"programmingJudgeResponseContent": {
                        "testcaseJudgeResults": {"1": {"result": "ACCEPTED", "testcaseScore": 100, "time": 0.012}}
                    }}
                ],
            }},
            request=request,
        )

    keeper, _ = _client(handler)
    detail = Submitter(keeper, Settings()).get_submission_detail("ex-1", "sub-1")
    assert detail["status"] == "ACCEPTED" and detail["score"] == 100
    assert len(detail["cases"]) == 1 and detail["cases"][0]["time_ms"] == 12
    assert detail["failing"] == []
    keeper.client.close()
