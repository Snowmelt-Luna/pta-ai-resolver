"""Protocol tests against PTA's real API shapes (verified with a live account)."""

from __future__ import annotations

import json

import httpx
import pytest

from app.core.pta.client import PtaClient, ProblemStore, parse_judge_detail
from app.core.pta.compilers import COMPILERS, get_compiler, pick_default, sort_codes
from app.core.pta.models import Problem, ProblemSet, ProblemType
from app.core.pta.session import SessionKeeper
from app.infra.config import Settings


class _StubSecrets:
    def get(self, key, default=""):
        return default

    def set(self, key, value):
        pass

    def delete(self, key):
        pass


def _client(handler) -> tuple[SessionKeeper, PtaClient]:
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
    return keeper, client


# --------------------------------------------------------------- compilers
def test_compiler_catalogue_covers_platform_codes() -> None:
    assert len(COMPILERS) == 36
    for code in ("GCC", "GXX", "GO", "JAVAC", "PYTHON3", "RUST", "NODE"):
        assert code in COMPILERS
    assert get_compiler("GCC").label == "C (gcc)"
    assert get_compiler("GO").prompt_name == "Go"
    assert get_compiler("PYTHON3").compiled is False


def test_compiler_sort_and_default() -> None:
    allowed = ["GCC", "GO", "JAVAC", "GXX", "PYTHON3", "ZZZ"]
    ordered = sort_codes(allowed)
    assert ordered[:2] == ["PYTHON3", "GXX"]
    assert ordered[-1] == "ZZZ"
    assert pick_default(["GCC", "GO"]) == "GCC"
    assert pick_default(["GCC", "GXX"], preferred="GXX") == "GXX"
    assert pick_default([]) == "PYTHON3"


# --------------------------------------------------------------- transport
def test_request_maps_platform_errors() -> None:
    cases = [
        (406, "", "NOT_AVAILABLE"),
        (401, "{}", "NOT_LOGGED_IN"),
        (403, json.dumps({"error": {"code": "PERMISSION_DENIED", "message": "无操作权限"}}), "PERMISSION_DENIED"),
        (429, "{}", "RATE_LIMITED"),
    ]
    for status, body, expected_code in cases:
        keeper, client = _client(lambda req, s=status, b=body: httpx.Response(s, text=b, request=req))
        with pytest.raises(Exception) as info:
            client.list_problem_sets()
        assert getattr(info.value, "code", "") == expected_code
        keeper.client.close()


def test_current_user_requests_json_accept_header() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"user": {"id": "u-1", "nickname": "花蝶恋"}}, request=request)

    keeper, client = _client(handler)
    user = client.current_user()
    assert user["id"] == "u-1"
    assert seen[0].url.host == "passport.pintia.cn"
    assert "application/json" in seen[0].headers.get("accept", "")
    keeper.client.close()


# ------------------------------------------------------------ problem sets
def test_list_problem_sets_requires_filter_and_maps_exam_id() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={
            "total": 1,
            "problemSets": [{
                "id": "ps-1", "name": "分支结构20261007", "type": "EXERCISE",
                "status": "PROCESSING", "timeType": "FIXED_TIME",
                "organizationName": "广州大学", "ownerNickname": "曹忠",
                "startAt": "2026-10-08T03:12:38Z", "endAt": "2026-12-30T16:11:00Z",
            }],
            "examIdByProblemSetId": {"ps-1": "ex-1"},
        }, request=request)

    keeper, client = _client(handler)
    sets = client.list_problem_sets()
    params = seen[0].url.params
    assert params["filter"] == "{}"
    assert params["order_by"] == "END_AT" and params["asc"] == "true"
    assert sets[0].id == "ps-1" and sets[0].exam_id == "ex-1"
    assert sets[0].title == "分支结构20261007" and sets[0].status == "PROCESSING"
    keeper.client.close()


def test_problem_set_meta_exposes_compilers_and_permission() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={
            "exam": {"id": "ex-1", "score": 620.0, "status": "PROCESSING", "ended": False},
            "problemSet": {
                "id": "ps-1", "name": "循环结构", "type": "EXERCISE",
                "problemSetConfig": {
                    "compilers": ["GCC", "GXX", "GO", "PYTHON3"],
                    "enableCustomTestData": True,
                    "scoringRule": "NORMAL",
                },
            },
            "status": "PROCESSING",
            "permission": {"permission": 47},
        }, request=request)

    keeper, client = _client(handler)
    meta = client.get_problem_set_meta("ps-1")
    assert meta["exam_id"] == "ex-1"
    assert meta["compilers"] == ["GCC", "GXX", "GO", "PYTHON3"]
    assert meta["enable_custom_test"] is True
    assert meta["permission"] == 47
    keeper.client.close()


def test_problem_set_can_submit_rules() -> None:
    # ``permission`` is a visibility bitmask (47 on ordinary course sets) and must not
    # gate submission; only an ended set / ended exam is read-only.
    active = ProblemSet(id="a", exam_id="e", status="PROCESSING", permission=47)
    ended = ProblemSet(id="b", exam_id="e", status="END", permission=0)
    closed = ProblemSet(id="c", exam_id="e", status="PROCESSING", permission=0, exam_ended=True)
    assert active.can_submit and not ended.can_submit and not closed.can_submit


# ----------------------------------------------------------------- problems
def test_exam_problems_parse_label_samples_and_limits() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={
            "examLabelByProblemSetProblemId": {"p-1": "7-1"},
            "organizationById": {"1": {"name": "浙江大学"}},
            "problemSetProblems": [{
                "id": "p-1", "type": "PROGRAMMING", "title": "计算摄氏温度", "score": 10,
                "author": "陈建海", "authorOrganizationId": "1", "difficulty": 0,
                "compiler": "NO_COMPILER", "problemStatus": "REVIEWED",
                "content": "给定华氏温度\n### 输入样例:\n```in\n150\n```\n### 输出样例:\n```out\nCelsius = 65\n```",
                "problemConfig": {"programmingProblemConfig": {
                    "timeLimit": 400, "memoryLimit": 65536, "codeSizeLimit": 16,
                    "exampleTestDatas": [{"input": "150\n", "output": "Celsius = 65\n"}],
                }},
            }],
        }, request=request)

    keeper, client = _client(handler)
    problems = client.list_exam_problems("ps-1", "PROGRAMMING")
    assert len(problems) == 1
    p = problems[0]
    assert p.id == "p-1" and p.label == "7-1" and p.title == "计算摄氏温度"
    assert p.score == 10 and p.organization == "浙江大学" and p.author == "陈建海"
    assert p.compiler == ""  # NO_COMPILER means "any"
    assert p.samples[0].input == "150" and p.samples[0].output == "Celsius = 65"
    assert (p.time_limit_ms, p.memory_limit_kb) == (400, 65536)
    keeper.client.close()


def test_whole_set_status_in_one_request() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(200, json={"problemStatus": [
            {"id": "p-1", "problemSubmissionStatus": "PROBLEM_ACCEPTED"},
            {"id": "p-2", "problemSubmissionStatus": "PROBLEM_WRONG_ANSWER"},
            {"id": "p-3", "problemSubmissionStatus": "PROBLEM_NO_ANSWER"},
        ]}, request=request)

    keeper, client = _client(handler)
    statuses = client.get_problem_status("ps-1")
    assert statuses == {
        "p-1": "PROBLEM_ACCEPTED", "p-2": "PROBLEM_WRONG_ANSWER", "p-3": "PROBLEM_NO_ANSWER",
    }
    assert len(seen) == 1 and seen[0].endswith("/exam-problem-status")
    keeper.client.close()


def test_choices_appended_when_statement_only_has_stem() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"problemSetProblems": [{
            "id": "m-1", "type": "MULTIPLE_CHOICE", "title": "单选", "content": "以下哪个正确？",
            "problemConfig": {"multipleChoiceConfig": {"choices": [
                {"label": "A", "content": "正确"}, {"label": "B", "content": "错误"},
            ]}},
        }]}, request=request)

    keeper, client = _client(handler)
    p = client.list_exam_problems("ps-1", "MULTIPLE_CHOICE")[0]
    assert "A. 正确" in p.content and "B. 错误" in p.content
    keeper.client.close()


# -------------------------------------------------------------- submissions
def test_submissions_cursor_paging_with_user_filter() -> None:
    pages = [
        {"submissions": [{"id": "s2", "problemSetProblemId": "p-1", "problemType": "PROGRAMMING",
                          "status": "ACCEPTED", "score": 10.0, "submitAt": "2026-12-26T09:00:00Z"}],
         "hasBefore": True},
        {"submissions": [{"id": "s1", "problemSetProblemId": "p-1", "problemType": "PROGRAMMING",
                          "status": "WRONG_ANSWER", "score": 0.0, "submitAt": "2026-12-25T09:00:00Z"}],
         "hasBefore": False},
    ]
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=pages.pop(0), request=request)

    keeper, client = _client(handler)
    subs = client.list_my_submissions("ps-1", "u-1")
    assert [s.id for s in subs] == ["s2", "s1"]
    assert subs[0].status == "ACCEPTED" and subs[1].score == 0.0
    assert json.loads(seen[0].url.params["filter"]) == {"userId": "u-1"}
    assert "before" not in seen[0].url.params
    assert seen[1].url.params["before"] == "s2"
    keeper.client.close()


def test_judge_detail_parses_cases_and_compile_result() -> None:
    payload = {
        "publicCases": {"0": True, "1": False},
        "submission": {
            "id": "s1", "status": "WRONG_ANSWER", "score": 3.0, "compiler": "GCC",
            "time": 0.02, "memory": 311296,
            "judgeResponseContents": [{"status": "WRONG_ANSWER", "programmingJudgeResponseContent": {
                "compilationResult": {"log": "warning", "success": True, "error": ""},
                "testcaseJudgeResults": {
                    "0": {"result": "ACCEPTED", "time": 0.01, "memory": 100, "testcaseScore": 3,
                          "stdout": "", "stderr": "", "exitcode": 0, "showOutput": False},
                    "1": {"result": "WRONG_ANSWER", "time": 0.02, "memory": 120, "testcaseScore": 0,
                          "stdout": "1 0", "stderr": "", "exitcode": 0, "showOutput": True},
                },
            }}],
        },
    }
    result = parse_judge_detail(payload, "s1")
    assert result.status == "WRONG_ANSWER" and result.score == 3.0
    assert result.compile.success and result.compile.log == "warning"
    assert len(result.cases) == 2
    assert result.cases[0].result == "ACCEPTED" and result.cases[0].is_public is True
    assert result.cases[1].shown is True and result.cases[1].stdout == "1 0"
    assert len(result.failing) == 1 and result.failing[0].name == "1"


def test_judge_detail_compile_error_has_no_cases() -> None:
    payload = {"submission": {
        "id": "s2", "status": "COMPILE_ERROR", "score": 0.0,
        "judgeResponseContents": [{"status": "COMPILE_ERROR", "programmingJudgeResponseContent": {
            "compilationResult": {"log": "a.c:1: error", "success": False, "error": ""},
            "testcaseJudgeResults": {},
        }}],
    }}
    result = parse_judge_detail(payload, "s2")
    assert result.status == "COMPILE_ERROR"
    assert result.compile.success is False and "error" in result.compile.log
    assert result.cases == [] and result.is_final


# --------------------------------------------------------------- submission
def test_submit_program_builds_body_and_online_debug_flag() -> None:
    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"submissionId": "sub-1"}, request=request)

    keeper, client = _client(handler)
    sid = client.submit_program("ex-1", "p-1", "print(1)", "PYTHON3")
    assert sid == "sub-1"
    detail = bodies[0]["details"][0]
    assert bodies[0]["problemType"] == "PROGRAMMING"
    assert detail["problemId"] == "0" and detail["problemSetProblemId"] == "p-1"
    assert detail["programmingSubmissionDetail"] == {"program": "print(1)", "compiler": "PYTHON3"}
    assert "customTestData" not in detail

    sid = client.submit_program("ex-1", "p-1", "print(1)", "GCC", test_input="10")
    detail = bodies[1]["details"][0]
    assert detail["customTestData"] == {"hasCustomTestData": True, "content": "10\n"}
    assert detail["programmingSubmissionDetail"]["compiler"] == "GCC"
    keeper.client.close()


def test_objective_submission_upserts_whole_type() -> None:
    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True}, request=request)

    keeper, client = _client(handler)
    client.submit_answers("ex-1", ProblemType.MULTIPLE_CHOICE, {"p1": {"answer": "B"}, "p2": {"answer": "A"}})
    assert bodies[0]["problemType"] == "MULTIPLE_CHOICE"
    assert len(bodies[0]["details"]) == 2
    assert bodies[0]["details"][0]["multipleChoiceSubmissionDetail"] == {"answer": "B"}
    keeper.client.close()


# ------------------------------------------------------------ local caching
def test_problem_store_roundtrip(tmp_path, monkeypatch) -> None:
    import app.infra.db as db_module

    monkeypatch.setattr(db_module, "db_path", lambda: tmp_path / "t.db")
    db_module.init_db(tmp_path / "t.db")

    ps = ProblemSet(id="ps-1", title="循环结构", exam_id="ex-1", status="PROCESSING",
                    permission=0, compilers=["GCC", "GO", "PYTHON3"], total_problems=3, total_score=30)
    ProblemStore.save_problem_set(ps)
    loaded_sets = ProblemStore.load_problem_sets()
    assert loaded_sets[0].compilers == ["GCC", "GO", "PYTHON3"] and loaded_sets[0].can_submit

    problems = [
        Problem(id="p-1", problem_set_id="ps-1", problem_type=ProblemType.PROGRAMMING,
                label="7-1", title="A", content="c", score=10, problem_status="PROBLEM_ACCEPTED",
                samples=[{"input": "1", "output": "2"}], time_limit_ms=400, memory_limit_kb=65536),
        Problem(id="p-2", problem_set_id="ps-1", problem_type=ProblemType.PROGRAMMING,
                label="7-2", title="B", score=20, problem_status="PROBLEM_NO_ANSWER"),
    ]
    ProblemStore.save_problems(problems)
    loaded = ProblemStore.load_problems("ps-1")
    assert [p.id for p in loaded] == ["p-1", "p-2"]
    assert loaded[0].label == "7-1" and loaded[0].samples[0].output == "2"
    assert loaded[0].time_limit_ms == 400

    changed = ProblemStore.update_statuses("ps-1", {"p-2": "PROBLEM_ACCEPTED"})
    assert changed >= 1
    assert ProblemStore.load_problems("ps-1")[1].is_accepted
