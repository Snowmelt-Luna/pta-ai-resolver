"""M1 tests: models, parsing, caching, session liveness and login cookie helpers."""

from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest

from app.core.pta.client import (
    PtaClient,
    ensure_choices,
    extract_samples,
    find_choices,
)
from app.core.pta.models import DETAIL_KEYS, ProblemType
from app.core.pta.session import SessionKeeper
from app.infra.config import Settings


def test_problem_type_detail_keys() -> None:
    assert DETAIL_KEYS[ProblemType.TRUE_OR_FALSE] == "trueOrFalseSubmissionDetail"
    assert DETAIL_KEYS[ProblemType.PROGRAMMING] == "programmingSubmissionDetail"
    assert len(DETAIL_KEYS) == len(ProblemType)


def test_find_and_ensure_choices() -> None:
    config = {
        "multipleChoiceConfig": {
            "choices": [
                {"label": "A", "content": "正确"},
                {"label": "B", "content": "错误"},
            ]
        }
    }
    assert find_choices(config) == [("A", "正确"), ("B", "错误")]
    stem = "判断以下说法是否正确"
    enriched = ensure_choices(stem, config)
    assert "A. 正确" in enriched and "B. 错误" in enriched
    # Must not duplicate when options already exist
    assert ensure_choices("题目\nA. 选项一", config) == "题目\nA. 选项一"


def test_extract_samples_from_config_and_content() -> None:
    from_config = extract_samples("题面", {"programmingConfig": {"sampleInput": "1 2\n", "sampleOutput": "3\n"}})
    assert len(from_config) == 1 and from_config[0].output == "3"

    statement = "描述\n输入样例:\n2 3\n输出样例:\n5\n提示:\n无"
    from_content = extract_samples(statement, {})
    assert len(from_content) == 1
    assert from_content[0].input == "2 3" and from_content[0].output == "5"


def test_sample_annotation_cleaning() -> None:
    statement = (
        "括号为说明无需输入输出\n### 输入样例:\n```in\n"
        "2              (repeat=2) \n3              (n=3)\n1 2 -6\t\t\n"
        "```\n\n### 输出样例:\n```out\nindex = 1\n```"
    )
    samples = extract_samples(statement, {})
    assert len(samples) == 1
    assert samples[0].input == "2\n3\n1 2 -6"
    assert samples[0].output == "index = 1"


def test_parse_problem_and_cache(tmp_path, monkeypatch) -> None:
    import app.infra.db as db_module

    monkeypatch.setattr(db_module, "db_path", lambda: tmp_path / "test.db")
    db_module.init_db(tmp_path / "test.db")

    raw = {
        "problemSetProblemId": "p-1",
        "problemType": "MULTIPLE_CHOICE",
        "content": "以下哪个正确？",
        "problemConfig": {"choices": [{"label": "A", "content": "一"}, {"label": "B", "content": "二"}]},
    }
    problem = PtaClient.parse_problem(raw, "ps-1", order_index=3)
    assert problem.id == "p-1"
    assert problem.problem_type == ProblemType.MULTIPLE_CHOICE
    assert "B. 二" in problem.content

    PtaClient.cache_problem_sets([{"id": "ps-1", "title": "练习一", "examId": "ex-1"}])
    PtaClient.cache_problems([problem])
    loaded = PtaClient.load_cached_problems("ps-1")
    assert len(loaded) == 1
    assert loaded[0].id == "p-1" and loaded[0].content == problem.content


@pytest.mark.parametrize(
    ("status", "body", "expected"),
    [
        (200, {"user": {"id": "u-1", "nickname": "蝶恋"}}, True),
        (200, {"data": {"id": "u-1", "email": "a@b.com"}}, True),
        (200, {"code": "USER_NOT_FOUND"}, False),
        (401, {}, False),
        (200, "<html>index</html>", False),
    ],
)
def test_session_check(status: int, body: object, expected: bool, tmp_path) -> None:
    settings = Settings()
    keeper = SessionKeeper(settings, secrets=SimpleNamespace(
        get=lambda key, default="": "",
        set=lambda key, value: None,
        delete=lambda key: None,
    ))
    keeper.set_cookies({"token": "t"}, persist=False)

    def handler(request: httpx.Request) -> httpx.Response:
        text = body if isinstance(body, str) else json.dumps(body)
        return httpx.Response(status, text=text, request=request)

    keeper.client.close()
    keeper.client = httpx.Client(
        transport=httpx.MockTransport(handler),
        base_url=settings.pta.base_url,
        trust_env=False,
    )
    assert keeper.check() is expected
    keeper.client.close()
