"""v0.5.0 regression tests: updates, exports, command palette and reliability fixes."""

from __future__ import annotations

import csv
import io
import os
import threading
import time
from datetime import datetime

import httpx
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app import __version__  # noqa: E402
from app.core import coordinator as coordinator_module  # noqa: E402
from app.core.coordinator import TaskCoordinator, _SolveRunnable  # noqa: E402
from app.core.export import (  # noqa: E402
    SUBMISSION_HEADERS,
    build_submission_csv,
    build_wrong_book_markdown,
    export_submissions_csv,
    export_wrong_book_markdown,
    query_export_submissions,
    query_wrong_problems,
)
from app.core.pta.client import ProblemStore, PtaClient  # noqa: E402
from app.core.pta.models import JudgeResult, Problem, ProblemSet, ProblemType  # noqa: E402
from app.core.pta.rate_limit import SubmissionGate  # noqa: E402
from app.core.pta.runner import PtaRunner  # noqa: E402
from app.core.pta.session import SessionKeeper  # noqa: E402
from app.core.pta.sync import sync_problem_sets, sync_problems  # noqa: E402
from app.core.task_queue import TaskQueue  # noqa: E402
from app.core.updates import (  # noqa: E402
    RELEASES_API_URL,
    RELEASES_PAGE_URL,
    ReleaseInfo,
    UpdateCheckError,
    fetch_latest_release,
    is_newer_version,
    parse_latest_release,
    version_key,
)
from app.infra.config import Settings, load_settings, save_settings  # noqa: E402
from app.infra.db import connect  # noqa: E402


class _StubSecrets:
    def get(self, key, default=""):
        return default

    def set(self, key, value):
        pass

    def delete(self, key):
        pass


# ------------------------------------------------------------------ updates
def test_update_version_comparison() -> None:
    assert version_key("v0.5.0") == (0, 5, 0, 1, ())
    assert is_newer_version("v0.5.1", "0.5.0") is True
    assert is_newer_version("0.5.0", "0.5.0") is False
    assert is_newer_version("0.5.0-beta.1", "0.5.0") is False
    assert is_newer_version("0.5.0", "0.5.0-beta.1") is True
    assert is_newer_version("0.5.0-beta.2", "0.5.0-beta.1") is True
    assert is_newer_version("0.5.0-beta.10", "0.5.0-beta.2") is True
    assert is_newer_version("1.0.0rc1", "0.9.0") is False
    assert is_newer_version("0.5.0.1", "0.5.0") is False
    assert is_newer_version("not-a-version", "0.5.0") is False


def test_parse_latest_release_prefers_windows_archive() -> None:
    payload = {
        "tag_name": "v0.5.1",
        "name": "v0.5.1 · 测试版本",
        "body": "## 更新内容\n- 新功能",
        "html_url": "https://github.com/Snowmelt-Luna/pta-ai-resolver/releases/tag/v0.5.1",
        "published_at": "2026-12-28T10:00:00Z",
        "assets": [
            {"name": "notes.zip", "browser_download_url": "https://example.com/notes.zip", "size": 10},
            {"name": "PTA-AI-Resolver-v0.5.1.zip",
             "browser_download_url": "https://example.com/PTA-AI-Resolver-v0.5.1.zip", "size": 12345},
        ],
    }
    info = parse_latest_release(payload, "0.5.0")
    assert info.version == "0.5.1"
    assert info.has_update is True
    assert info.download_name == "PTA-AI-Resolver-v0.5.1.zip"
    assert info.download_size == 12345
    assert "新功能" in info.notes

    unsafe = parse_latest_release(
        {"tag_name": "v0.4.0", "html_url": "javascript:alert(1)", "assets": []}, "0.5.0"
    )
    assert unsafe.has_update is False
    assert unsafe.html_url == RELEASES_PAGE_URL
    with pytest.raises(UpdateCheckError):
        parse_latest_release({"tag_name": "broken"}, "0.5.0")


def test_fetch_latest_release_with_mock_transport() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={
            "tag_name": "v0.5.1", "name": "v0.5.1", "body": "notes",
            "html_url": "https://github.com/Snowmelt-Luna/pta-ai-resolver/releases/tag/v0.5.1",
            "assets": [],
        })

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        info = fetch_latest_release("0.5.0", client=client)
    assert info.has_update is True and info.version == "0.5.1"
    assert str(seen[0].url) == RELEASES_API_URL

    def forbidden(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(403)

    with httpx.Client(transport=httpx.MockTransport(forbidden)) as client:
        with pytest.raises(UpdateCheckError, match="限流"):
            fetch_latest_release("0.5.0", client=client)


def test_update_dialog_choices(qapp) -> None:
    from app.ui.widgets.update_dialog import UpdateDialog

    info = ReleaseInfo(
        version="9.9.9", tag_name="v9.9.9", title="v9.9.9", notes="更新说明示例",
        html_url="https://example.com/release", published_at="2026-12-28T10:00:00Z",
        download_name="PTA-AI-Resolver-v9.9.9.zip", download_size=1024 * 1024, has_update=True,
    )
    dialog = UpdateDialog(None, info, "0.5.0")
    try:
        assert dialog.notes_edit.toPlainText() == "更新说明示例"
        dialog.skip_button.click()
        assert dialog.choice == "skip"
    finally:
        dialog.deleteLater()
    dialog = UpdateDialog(None, info, "0.5.0")
    try:
        dialog.download_button.click()
        assert dialog.choice == "download"
    finally:
        dialog.deleteLater()


def test_settings_update_preferences_and_atomic_write(tmp_path) -> None:
    settings = Settings()
    assert settings.updates.auto_check is True
    settings.updates.auto_check = False
    settings.updates.skipped_version = "9.9.9"
    path = save_settings(settings)
    assert path.exists()
    assert not (path.parent / ".config.json.tmp").exists()
    loaded = load_settings()
    assert loaded.updates.auto_check is False
    assert loaded.updates.skipped_version == "9.9.9"


# ------------------------------------------------------------ command palette
def test_command_palette_filters_and_invokes(qapp) -> None:
    from app.ui.widgets.command_palette import CommandPalette, PaletteCommand

    calls: list[str] = []
    commands = [
        PaletteCommand("打开题库", "进入三栏刷题工作区", "solver problem 题库", lambda: calls.append("solver")),
        PaletteCommand("检查更新", "访问 GitHub Releases", "update release 更新", lambda: calls.append("update")),
    ]
    palette = CommandPalette(None, commands)
    try:
        assert palette.list.count() == 2
        palette.search_edit.setText("更新")
        assert palette.list.count() == 1
        assert palette._filtered[0].title == "检查更新"
        palette._activate_current()
        qapp.processEvents()
        assert calls == ["update"]
        palette.search_edit.setText("不存在的关键词")
        assert palette.list.count() == 0
    finally:
        palette.deleteLater()


# -------------------------------------------------------------------- export
def _seed_export_data() -> None:
    ProblemStore.save_problem_set(ProblemSet(id="ps-export", title="课程 A", exam_id="ex-1"))
    ProblemStore.save_problems([
        Problem(id="p-1", problem_set_id="ps-export", label="7-1", title="求和", score=10,
                order_index=1, problem_type=ProblemType.PROGRAMMING,
                problem_status="PROBLEM_WRONG_ANSWER"),
        Problem(id="p-2", problem_set_id="ps-export", label="7-2", title="已通过题", score=20,
                order_index=2, problem_status="PROBLEM_ACCEPTED"),
    ])
    with connect() as conn:
        conn.execute(
            "INSERT INTO submissions (id, problem_set_id, problem_set_problem_id, problem_type, "
            "status, score, compiler, time_sec, memory_bytes, submitted_at, is_preview, source) "
            "VALUES ('sub-1','ps-export','p-1','PROGRAMMING','WRONG_ANSWER',2.5,'GCC',1.234,2097152,"
            "'2026-12-28 10:00:00',0,'local')"
        )
        conn.execute(
            "INSERT INTO submissions (id, problem_set_id, problem_set_problem_id, problem_type, "
            "status, score, compiler, submitted_at, is_preview, source) "
            "VALUES ('sub-preview','ps-export','p-1','PROGRAMMING','WRONG_ANSWER',0,'GCC',"
            "'2026-12-28 11:00:00',1,'local')"
        )
        conn.execute(
            "INSERT INTO drafts (problem_id, code, compiler) VALUES ('p-1', 'int main(){}', 'GCC')"
        )


def test_submission_csv_export(tmp_path) -> None:
    _seed_export_data()
    with connect() as conn:
        conn.execute("UPDATE problems SET title=? WHERE id='p-1'", ('=HYPERLINK("https://example.invalid")',))
    rows = query_export_submissions()
    assert len(rows) == 1
    text = build_submission_csv(rows)
    parsed = list(csv.reader(io.StringIO(text)))
    assert tuple(parsed[0]) == SUBMISSION_HEADERS
    assert parsed[1][1] == "课程 A" and parsed[1][2] == "7-1" and parsed[1][4] == "WRONG_ANSWER"
    assert parsed[1][3].startswith("'=HYPERLINK")
    assert parsed[1][9] == "本机提交" and parsed[1][10] == "sub-1"
    target = tmp_path / "submissions.csv"
    assert export_submissions_csv(target) == 1
    raw = target.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf") and not raw.startswith(b"\xef\xbb\xbf\xef\xbb\xbf")


def test_wrong_book_markdown_export(tmp_path) -> None:
    _seed_export_data()
    with connect() as conn:
        conn.execute(
            "UPDATE drafts SET code=? WHERE problem_id='p-1'",
            ("```python\nprint(1)\n```",),
        )
    rows = query_wrong_problems()
    assert [row["id"] for row in rows] == ["p-1"]
    markdown = build_wrong_book_markdown(rows, exported_at=datetime(2026, 12, 28, 10, 0))
    assert markdown.startswith("# PTA 错题本")
    assert "## 课程 A" in markdown and "### 7-1 求和" in markdown
    assert "本机草稿（GCC）" in markdown and "````text\n```python" in markdown
    assert "已通过题" not in markdown
    assert f"v{__version__}" in markdown
    target = tmp_path / "wrong-book.md"
    assert export_wrong_book_markdown(target) == 1
    assert "7-1 求和" in target.read_text(encoding="utf-8")


# ----------------------------------------------------------- reliability fixes
def test_task_queue_uses_runnable_ok_flag() -> None:
    queue = TaskQueue()
    queue.start([
        Problem(id="p-1", problem_set_id="ps-1"),
        Problem(id="p-2", problem_set_id="ps-1"),
        Problem(id="p-3", problem_set_id="ps-1"),
    ])
    queue.mark_done("p-1", "OBJECTIVE_SAVED", ok=True)
    queue.mark_done("p-2", "ACCEPTED", ok=True)
    queue.mark_done("p-3", "SAMPLE_FAILED", ok=False)
    assert queue.get("p-1").state == "done"
    assert queue.get("p-2").state == "done"
    assert queue.get("p-3").state == "failed"


def test_runnable_emits_done_even_when_provider_init_fails(monkeypatch) -> None:
    class BoomProvider:
        def __init__(self, *_args, **_kwargs):
            raise RuntimeError("secret store unavailable")

    monkeypatch.setattr(coordinator_module, "CloudProvider", BoomProvider)
    settings = Settings()
    records = [
        {"name": "JSESSIONID", "value": "main", "domain": "pintia.cn", "path": "/"},
        {"name": "JSESSIONID", "value": "passport", "domain": "passport.pintia.cn", "path": "/"},
    ]
    runnable = _SolveRunnable(settings, records, "ex-1", Problem(id="p-1", problem_set_id="ps-1"))
    assert len(runnable.cookie_records) == 2
    results = []
    runnable.signals.done.connect(results.append)
    runnable.run()
    assert len(results) == 1
    assert results[0].status == "INTERNAL_ERROR" and results[0].ok is False


def test_cookie_domain_scope_is_retained_in_worker_session() -> None:
    session = SessionKeeper(Settings(), secrets=_StubSecrets())
    try:
        session.set_cookie_records([
            {"name": "JSESSIONID", "value": "main", "domain": "pintia.cn", "path": "/"},
            {"name": "JSESSIONID", "value": "passport", "domain": "passport.pintia.cn", "path": "/"},
        ], persist=False)
        values = sorted(
            (cookie.domain, cookie.value) for cookie in session.client.cookies.jar
            if cookie.name == "JSESSIONID"
        )
        assert values == [("passport.pintia.cn", "passport"), ("pintia.cn", "main")]
    finally:
        session.client.close()


def test_submission_gate_serializes_workers() -> None:
    gate = SubmissionGate()
    stamps: list[float] = []

    def worker() -> None:
        gate.wait(0.08)
        stamps.append(time.monotonic())

    gate.wait(0.001)
    threads = [threading.Thread(target=worker) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    stamps.sort()
    assert len(stamps) == 3
    assert all(stamps[index + 1] - stamps[index] >= 0.06 for index in range(2))


def test_runner_runtime_error_is_not_time_limit() -> None:
    assert PtaRunner._map_status("RUNTIME_ERROR", "") == "RE"
    assert PtaRunner._map_status("RUNTIME_EXCEPTION", "") == "RE"
    assert PtaRunner._map_status("TIME_LIMIT_EXCEEDED", "") == "TLE"


def test_submit_poll_failure_returns_submission_id() -> None:
    settings = Settings()
    session = SessionKeeper(settings, secrets=_StubSecrets())
    client = PtaClient(session)
    runner = PtaRunner(client, poll_interval=0.0, submit_interval=0.0)
    problem = Problem(id="p-1", problem_set_id="ps-1")
    client.submit_program = lambda *_args, **_kwargs: "sub-unknown"  # type: ignore[method-assign]
    runner._record_submission = lambda *_args, **_kwargs: None  # type: ignore[method-assign]

    def fail_poll(*_args, **_kwargs):
        raise RuntimeError("429 during poll")

    runner._poll = fail_poll  # type: ignore[method-assign]
    try:
        sid, judged = runner.submit("ex-1", problem, "print(1)")
        assert sid == "sub-unknown" and judged is None
    finally:
        session.client.close()


def test_sync_failure_preserves_cached_totals_and_status() -> None:
    ProblemStore.save_problem_set(
        ProblemSet(id="ps-1", title="集合", exam_id="ex-1", total_problems=5, total_score=50)
    )
    ProblemStore.save_problems([
        Problem(id="p-1", problem_set_id="ps-1", title="题1", problem_status="PROBLEM_ACCEPTED")
    ])

    class PartialClient:
        def list_problem_sets(self):
            return [ProblemSet(id="ps-1", title="集合")]

        def get_problem_set_meta(self, _set_id):
            return {"exam_id": "ex-1", "status": "PROCESSING", "permission": 47,
                    "compilers": ["PYTHON3"], "enable_custom_test": True, "scoring_rule": "",
                    "exam_ended": False, "exam_end_at": None, "exam_start_at": None}

        def get_summaries(self, _set_id):
            raise RuntimeError("temporary 429")

        def fetch_all_problems(self, _set_id):
            return [Problem(id="p-1", problem_set_id="ps-1", title="题1", problem_status="PROBLEM_NO_ANSWER")]

        def get_problem_status(self, _set_id):
            raise RuntimeError("temporary 429")

    sync_problem_sets(PartialClient())  # type: ignore[arg-type]
    saved_set = ProblemStore.load_problem_sets()[0]
    assert saved_set.total_problems == 5 and saved_set.total_score == 50
    sync_problems(PartialClient(), "ps-1")  # type: ignore[arg-type]
    assert ProblemStore.load_problems("ps-1")[0].problem_status == "PROBLEM_ACCEPTED"


def test_solver_flushes_draft_before_switch_and_locks_required_compiler(qapp) -> None:
    from app.ui.interface.solver import SolverPage

    ProblemStore.save_problem_set(ProblemSet(
        id="ps-1", title="集合", exam_id="ex-1", status="PROCESSING", compilers=["PYTHON3", "GCC"]
    ))
    ProblemStore.save_problems([
        Problem(id="p-1", problem_set_id="ps-1", label="7-1", title="题1", compiler="GCC",
                problem_status="PROBLEM_NO_ANSWER"),
        Problem(id="p-2", problem_set_id="ps-1", label="7-2", title="题2",
                problem_status="PROBLEM_ACCEPTED"),
    ])
    settings = Settings()
    session = SessionKeeper(settings, secrets=_StubSecrets())
    coordinator = TaskCoordinator(settings, session)
    client = PtaClient(session)
    runner = PtaRunner(client)
    page = SolverPage(settings, coordinator, runner, client)
    try:
        page.set_combo.blockSignals(True)
        page.set_combo.setCurrentIndex(page.set_combo.findData("ps-1"))
        page.set_combo.blockSignals(False)
        page._load_set("ps-1")
        page._select_problem("p-1", force=True)
        assert page.compiler_combo.isEnabled() is False
        assert page.compiler_combo.currentData() == "GCC"
        assert page._resolved_compiler(page._current) == "GCC"

        page.editor.setPlainText("int main() { return 0; }")
        assert page._draft_timer.isActive()
        page._select_problem("p-2", force=True)
        with connect() as conn:
            draft = conn.execute("SELECT code, compiler FROM drafts WHERE problem_id='p-1'").fetchone()
        assert draft["code"] == "int main() { return 0; }"
        assert draft["compiler"] == "GCC"
        assert page.compiler_combo.isEnabled() is True

        page._on_filter("wrong")
        assert [p.id for p in page._visible] == []
        assert page._current is None
    finally:
        page.close()
        page.deleteLater()
        session.client.close()


def test_select_all_enabled_across_filters_when_visible_unchecked(qapp) -> None:
    from app.ui.interface.solver import SolverPage

    ProblemStore.save_problem_set(ProblemSet(
        id="ps-1", title="集合", exam_id="ex-1", status="PROCESSING"
    ))
    ProblemStore.save_problems([
        Problem(id="p-1", problem_set_id="ps-1", title="题1", problem_status="PROBLEM_ACCEPTED"),
        Problem(id="p-2", problem_set_id="ps-1", title="题2", problem_status="PROBLEM_WRONG_ANSWER"),
    ])
    settings = Settings()
    session = SessionKeeper(settings, secrets=_StubSecrets())
    coordinator = TaskCoordinator(settings, session)
    client = PtaClient(session)
    runner = PtaRunner(client)
    page = SolverPage(settings, coordinator, runner, client)
    try:
        page._load_set("ps-1")
        page._on_filter("wrong")
        page.select_all_button.click()
        assert page._checked == {"p-2"}
        page._on_filter("accepted")
        assert page.select_all_button.isEnabled() is True
        page.select_all_button.click()
        assert page._checked == {"p-1", "p-2"}
    finally:
        page.close()
        page.deleteLater()
        session.client.close()


def test_empty_filter_flushes_pending_draft(qapp) -> None:
    from app.ui.interface.solver import SolverPage

    ProblemStore.save_problem_set(ProblemSet(
        id="ps-1", title="集合", exam_id="ex-1", status="PROCESSING"
    ))
    ProblemStore.save_problems([
        Problem(id="p-1", problem_set_id="ps-1", title="题1", problem_status="PROBLEM_NO_ANSWER")
    ])
    settings = Settings()
    session = SessionKeeper(settings, secrets=_StubSecrets())
    coordinator = TaskCoordinator(settings, session)
    client = PtaClient(session)
    runner = PtaRunner(client)
    page = SolverPage(settings, coordinator, runner, client)
    try:
        page._load_set("ps-1")
        page.editor.setPlainText("latest unsaved code")
        page._keyword = "no-such-problem"
        page._after_filter_changed()
        assert page._visible == [] and page._current is None
        with connect() as conn:
            row = conn.execute("SELECT code FROM drafts WHERE problem_id='p-1'").fetchone()
        assert row["code"] == "latest unsaved code"
    finally:
        page.close()
        page.deleteLater()
        session.client.close()


def test_batch_submit_uses_set_permission_and_calls_runner(qapp, monkeypatch) -> None:
    import app.ui.interface.solver as solver_module
    from app.ui.interface.solver import SolverPage

    ProblemStore.save_problem_set(ProblemSet(
        id="ps-1", title="集合", exam_id="ex-1", status="PROCESSING", compilers=["PYTHON3"]
    ))
    ProblemStore.save_problems([
        Problem(id="p-1", problem_set_id="ps-1", label="7-1", title="题1",
                problem_status="PROBLEM_NO_ANSWER")
    ])
    with connect() as conn:
        conn.execute(
            "INSERT INTO drafts (problem_id, code, compiler) VALUES ('p-1', 'print(1)', 'PYTHON3')"
        )
    settings = Settings()
    session = SessionKeeper(settings, secrets=_StubSecrets())
    session.cookie_records = [{"name": "PTASession", "value": "t", "domain": "pintia.cn", "path": "/"}]
    coordinator = TaskCoordinator(settings, session)
    client = PtaClient(session)
    runner = PtaRunner(client)
    page = SolverPage(settings, coordinator, runner, client)
    submitted: list[tuple] = []

    def fake_submit(exam_id, problem, code, compiler, **_kwargs):
        submitted.append((exam_id, problem.id, code, compiler))
        return "sub-1", JudgeResult(status="ACCEPTED", score=10)

    def fake_run_async(function, on_done=None, on_error=None):
        result = function()
        if on_done is not None:
            on_done(result)

    page.runner.submit = fake_submit  # type: ignore[method-assign]
    monkeypatch.setattr(solver_module, "run_async", fake_run_async)
    try:
        page._load_set("ps-1")
        page._checked = {"p-1"}
        page._batch_submit()
        assert submitted == [("ex-1", "p-1", "print(1)", "PYTHON3")]
        assert ProblemStore.load_problems("ps-1")[0].problem_status == "PROBLEM_ACCEPTED"
        assert page._async_ops == 0
    finally:
        page.close()
        page.deleteLater()
        session.client.close()


def test_connection_badge_invalidates_on_edit(qapp) -> None:
    from app.ui.interface.settings import SettingsPage

    page = SettingsPage()
    try:
        token = page._test_token
        page.conn_pill.setVisible(True)
        page._on_test_done((0.2, "OK"), token)
        assert page.conn_pill.isHidden() is False
        page._invalidate_connection()
        assert page.conn_pill.isHidden() is True
        page._on_test_done((0.3, "OK"), token)
        assert page.conn_pill.isHidden() is True

        current_token = page._test_token
        page.conn_pill.setVisible(True)
        page._on_test_done((0.2, "OK"), current_token)
        assert page.conn_pill.isHidden() is False
        page.preset_combo.setCurrentIndex(1)
        assert page.conn_pill.isHidden() is True
        assert page.model_edit.text()
    finally:
        page.close()
        page.deleteLater()
