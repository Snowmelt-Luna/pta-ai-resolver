"""v0.4.0 regression tests: concurrency, persistence, UX contracts and UI smoke."""

from __future__ import annotations

import os

import httpx
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


from app.core.coordinator import TaskCoordinator, _SolveRunnable  # noqa: E402
from app.core.pta.client import PtaClient, PtaError, parse_judge_detail  # noqa: E402
from app.core.pta.custom_samples import (  # noqa: E402
    clear_accepted_drafts,
    draft_problem_ids,
    load_custom_samples,
    save_custom_sample,
)
from app.core.pta.rate_limit import PtaRateLimiter, global_limiter, retry_delay  # noqa: E402
from app.core.pta.session import SessionKeeper  # noqa: E402
from app.core.pta.sync import FILTERS, filter_problems  # noqa: E402
from app.core.solver.provider import ProviderError, extract_json  # noqa: E402
from app.infra.config import Settings, load_settings, save_settings  # noqa: E402
from app.infra.db import SCHEMA_VERSION, connect, init_db  # noqa: E402
from app.infra.logger import configure_logger  # noqa: E402
from app.ui.widgets.judge_panel import view_from_solve  # noqa: E402
from app.ui.widgets.toast import ToastCard  # noqa: E402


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
    keeper.set_cookies({"PTASession": "t"}, persist=False)
    keeper.client.close()
    keeper.client = httpx.Client(
        transport=httpx.MockTransport(handler),
        base_url=settings.pta.base_url,
        trust_env=False,
    )
    client = PtaClient(keeper)
    client.min_interval = 0.0
    client.max_retries = 1
    return keeper, client


# ---------------------------------------------------------------- rate limit
def test_global_limiter_cooldown_is_shared():
    limiter = PtaRateLimiter(min_interval=0.0)
    assert limiter.cooldown_remaining() == 0.0
    delay = limiter.penalize("2", base=5.0)
    assert delay == 2.0
    assert 1.5 <= limiter.cooldown_remaining() <= 2.1
    assert limiter.cooldowns == 1
    limiter.reset()
    assert limiter.cooldown_remaining() == 0.0
    assert 1.4 <= retry_delay(1, base=1.0) <= 2.6


def test_post_is_never_retried_on_429():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.method)
        return httpx.Response(429, text="{}", headers={"Retry-After": "1"}, request=request)

    keeper, client = _client(handler)
    with pytest.raises(PtaError) as info:
        client.submit_program("ex-1", "p-1", "print(1)", "PYTHON3")
    assert info.value.code == "RATE_LIMITED"
    assert calls == ["POST"]
    assert global_limiter().cooldown_remaining() > 0
    global_limiter().reset()
    keeper.client.close()


def test_get_retries_429_and_honours_retry_after():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.method)
        if len(calls) == 1:
            return httpx.Response(429, text="{}", headers={"Retry-After": "0.01"}, request=request)
        return httpx.Response(200, json={"problemSets": []}, request=request)

    keeper, client = _client(handler)
    assert client.list_problem_sets() == []
    assert calls == ["GET", "GET"]
    global_limiter().reset()
    keeper.client.close()


# ------------------------------------------------------------ parsing safety
def test_extract_json_normalises_malformed_output():
    with pytest.raises(ProviderError):
        extract_json("```json\n{broken json\n```")
    assert extract_json('text before {"code": "print(1)"} after') == {"code": "print(1)"}


def test_judge_detail_tolerates_non_numeric_fields():
    payload = {"submission": {
        "id": "s-1", "status": "ACCEPTED", "time": "bad", "memory": None,
        "judgeResponseContents": [{"programmingJudgeResponseContent": {
            "testcaseJudgeResults": {"0": {"result": "ACCEPTED", "time": "nan", "memory": "x", "exitcode": "y"}},
        }}],
    }}
    result = parse_judge_detail(payload, "s-1")
    assert result.time_sec == 0.0 and result.memory_bytes == 0
    assert result.cases[0].time_sec == 0.0 and result.cases[0].exit_code == 0


# --------------------------------------------------------------- persistence
def test_schema_v3_has_custom_samples_and_connect_is_idempotent(tmp_path, monkeypatch):
    import app.infra.db as db_module

    target = tmp_path / "v3.db"
    monkeypatch.setattr(db_module, "db_path", lambda: target)
    init_db(target)
    with connect() as conn:
        assert conn.execute("SELECT value FROM kv WHERE key='schema_version'").fetchone()[0] == str(SCHEMA_VERSION)
        cols = {row[1] for row in conn.execute("PRAGMA table_info(custom_samples)")}
    assert {"problem_id", "seq", "input", "output"} <= cols
    save_custom_sample("p-1", "2 3\n", "5")
    assert [(s.input, s.output) for s in load_custom_samples("p-1")] == [("2 3", "5")]
    with connect() as conn:
        conn.execute("INSERT INTO drafts (problem_id, code) VALUES ('p-1', 'print(5)')")
        conn.execute("INSERT INTO problems (id, problem_set_id, problem_status) VALUES ('p-1', 'ps-1', 'PROBLEM_ACCEPTED')")
    assert "p-1" in draft_problem_ids()
    assert clear_accepted_drafts() == 1
    assert "p-1" not in draft_problem_ids()


def test_logger_is_isolated_to_configured_root(tmp_path):
    configure_logger(tmp_path)
    from app.infra.logger import logger

    logger.info("v040-isolation-probe")
    assert (tmp_path / "app.log").is_file()
    assert "v040-isolation-probe" in (tmp_path / "app.log").read_text(encoding="utf-8")


def test_session_main_site_probe_uses_empty_filter():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.params.get("filter"))
        return httpx.Response(200, json={"problemSets": []}, request=request)

    keeper, _client_obj = _client(handler)
    keeper.client.close()
    keeper.client = httpx.Client(
        transport=httpx.MockTransport(handler), base_url=Settings().pta.base_url, trust_env=False
    )
    assert keeper.check_main_site() is True
    assert seen == ["{}"]
    keeper.client.close()


# -------------------------------------------------------------- settings/UX
def test_settings_validation_and_opt_in_defaults():
    s = Settings()
    assert s.automation.auto_write_objective is False
    assert s.automation.auto_submit_programming is False
    with pytest.raises(ValueError):
        Settings.model_validate({"api": {"base_url": "ftp://example.com"}})
    save_settings(s)
    assert load_settings().api.preset == s.api.preset


def test_filter_problems_supports_drafts():
    from app.core.pta.models import Problem

    problems = [Problem(id="p-1", problem_set_id="ps-1"), Problem(id="p-2", problem_set_id="ps-1")]
    assert any(k == "drafts" for k, _ in FILTERS)
    assert [p.id for p in filter_problems(problems, "drafts", draft_ids={"p-2"})] == ["p-2"]


def test_coordinator_runnable_is_not_auto_deleted():
    s = Settings()
    session = SessionKeeper(s, secrets=_StubSecrets())
    TaskCoordinator(s, session)
    runnable = _SolveRunnable(s, session.cookies, "ex-1",
                              __import__("app.core.pta.models", fromlist=["Problem"]).Problem(id="p-1", problem_set_id="ps-1"))
    assert runnable.autoDelete() is False
    session.client.close()


def test_judge_panel_distinguishes_sample_vs_submitted():
    from app.core.solver.loop import SolveResult

    sample = view_from_solve(SolveResult("p-1", True, "AC", code="print(1)"))
    submitted = view_from_solve(SolveResult("p-1", True, "ACCEPTED", code="print(1)"))
    assert "未提交" in sample.title
    assert "全部评测" in submitted.title
    assert view_from_solve(SolveResult("p-1", False, "BAD_FORMAT")).pill == "格式错误"


def test_topbar_supports_failed_set_retry_signal(qapp):
    from app.ui.main_window import TopBar

    bar = TopBar()
    hits = []
    bar.retry_failed_requested.connect(lambda: hits.append(1))
    bar.set_failed_sets(2)
    assert bar._failed_count == 2
    bar.set_failed_sets(0)
    assert bar._failed_count == 0
    bar.close()
    bar.deleteLater()


def test_toast_wordwrap_label_does_not_cap_width(qapp):
    card = ToastCard("info", "标题", "一段比较长的说明文字需要自动换行而不是被压扁")
    assert card.content_label.maximumWidth() >= 16777215 - 1
    card.deleteLater()


def test_render_markdown_does_not_download_uncached_images(tmp_path, monkeypatch):
    import app.ui.widgets.statement_view as sv

    monkeypatch.setattr(sv, "is_cached", lambda _url: None)
    monkeypatch.setattr(sv, "ensure_cached", lambda *_a, **_k: pytest.fail("UI thread must not download"))
    html = sv.render_markdown("题面 ![图](~/missing-image.png)")
    assert "[图片" in html


def test_frozen_qt_bootstrap_is_noop_in_source_checkout():
    from main import _configure_frozen_qt

    before = dict(os.environ)
    _configure_frozen_qt()
    assert os.environ.get("QTWEBENGINEPROCESS_PATH") == before.get("QTWEBENGINEPROCESS_PATH")


def test_bundle_verifier_detects_missing_resources(tmp_path):
    from tools.verify_bundle import verify

    missing = verify(tmp_path)
    assert "PTA-AI-Resolver.exe" in missing
    assert any("QtWebEngineProcess.exe" in item for item in missing)


def test_bundle_verifier_supports_internal_layout(tmp_path):
    from tools.verify_bundle import verify

    root = tmp_path / "PTA-AI-Resolver"
    internal = root / "_internal"
    root.mkdir(parents=True, exist_ok=True)
    (root / "PTA-AI-Resolver.exe").touch()
    for rel in (
        "app/resources/app.png",
        "app/resources/fonts/HarmonyOS_Sans_SC_Regular.ttf",
        "app/resources/fonts/HarmonyOS_Sans_SC_Medium.ttf",
        "app/resources/fonts/HarmonyOS_Sans_SC_Bold.ttf",
    ):
        (internal / rel).parent.mkdir(parents=True, exist_ok=True)
        (internal / rel).touch()
    qt = internal / "PyQt6" / "Qt6"
    for rel in (
        "bin/Qt6WebEngineCore.dll",
        "bin/Qt6WebEngineWidgets.dll",
        "bin/QtWebEngineProcess.exe",
        "plugins/platforms/qwindows.dll",
        "resources/qtwebengine_resources.pak",
        "resources/icudtl.dat",
        "resources/v8_context_snapshot.bin",
    ):
        (qt / rel).parent.mkdir(parents=True, exist_ok=True)
        (qt / rel).touch()
    assert verify(root) == []


def test_select_all_visible_respects_filter(qapp):
    from app.core.coordinator import TaskCoordinator
    from app.core.pta.client import PtaClient
    from app.core.pta.runner import PtaRunner
    from app.ui.interface.solver import SolverPage

    with connect() as conn:
        conn.execute(
            "INSERT INTO problem_sets (id, title, exam_id, status) VALUES ('ps-1', '集合', 'ex-1', 'PROCESSING')"
        )
        conn.executemany(
            "INSERT INTO problems (id, problem_set_id, title, problem_status) VALUES (?, 'ps-1', ?, ?)",
            [
                ("p-1", "题1", "PROBLEM_ACCEPTED"),
                ("p-2", "题2", "PROBLEM_WRONG_ANSWER"),
                ("p-3", "题3", "PROBLEM_NO_ANSWER"),
            ],
        )
    s = Settings()
    session = SessionKeeper(s, secrets=_StubSecrets())
    coord = TaskCoordinator(s, session)
    client = PtaClient(session)
    runner = PtaRunner(client)
    page = SolverPage(s, coord, runner, client)
    try:
        page.set_combo.blockSignals(True)
        page.set_combo.setCurrentIndex(page.set_combo.findData("ps-1"))
        page.set_combo.blockSignals(False)
        page._load_set("ps-1")
        page._on_filter("wrong")
        assert [p.id for p in page._visible] == ["p-2"]
        page.select_all_button.click()
        assert page._checked == {"p-2"}
        assert page._rows["p-2"]._checked is True
        assert set(page._rows) == {"p-2"}
        assert page.select_all_button.isEnabled() is False
        page.select_none_button.click()
        assert page._checked == set()
        assert page.batch_bar.isHidden() is True
        page._on_filter("all")
        page.select_all_button.click()
        assert page._checked == {"p-1", "p-2", "p-3"}
    finally:
        page.close()
        page.deleteLater()
        session.client.close()


def test_batch_submit_done_keeps_status_on_non_terminal_judge(qapp):
    from app.core.coordinator import TaskCoordinator
    from app.core.pta.client import ProblemStore, PtaClient
    from app.core.pta.models import JudgeResult, Problem, ProblemType
    from app.core.pta.runner import PtaRunner
    from app.ui.interface.solver import SolverPage

    with connect() as conn:
        conn.execute(
            "INSERT INTO problem_sets (id, title, exam_id, status) VALUES ('ps-1', '集合', 'ex-1', 'PROCESSING')"
        )
        conn.execute(
            "INSERT INTO problems (id, problem_set_id, title, problem_status) VALUES ('p-1', 'ps-1', '题1', 'PROBLEM_NO_ANSWER')"
        )
    s = Settings()
    session = SessionKeeper(s, secrets=_StubSecrets())
    coord = TaskCoordinator(s, session)
    client = PtaClient(session)
    runner = PtaRunner(client)
    page = SolverPage(s, coord, runner, client)
    try:
        problem = Problem(id="p-1", problem_set_id="ps-1", problem_type=ProblemType.PROGRAMMING,
                          title="题1", problem_status="PROBLEM_NO_ANSWER")
        page._on_batch_submit_done([(problem, "s-1", JudgeResult(status="JUDGING", timed_out=True))])
        assert ProblemStore.load_problems("ps-1")[0].problem_status == "PROBLEM_NO_ANSWER"
        page._on_batch_submit_done([(problem, "s-2", JudgeResult(status="WRONG_ANSWER"))])
        assert ProblemStore.load_problems("ps-1")[0].problem_status == "PROBLEM_WRONG_ANSWER"
    finally:
        page.close()
        page.deleteLater()
        session.client.close()
