"""Run code on PTA's own judge: online debug (free) and formal submission.

PTA's online debug uses the regular submission endpoint with an extra
``customTestData`` block and returns results through
``GET /api/submissions/{sid}?custom_test_data_submission=true``.  It runs on the
platform's judge, so any of the 36 compilers works without local toolchains and
the result never touches the score or the submission history.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from app.core.events import bus
from app.core.pta.client import PtaClient, PtaError
from app.core.pta.compilers import DEFAULT_COMPILER, normalize
from app.core.pta.models import JudgeResult, Problem, ProblemType
from app.core.pta.rate_limit import global_submission_gate
from app.infra.db import connect
from app.infra.logger import logger

_TERMINAL_FAILURES = frozenset({
    "WRONG_ANSWER", "COMPILE_ERROR", "RUNTIME_ERROR", "TIME_LIMIT_EXCEEDED",
    "MEMORY_LIMIT_EXCEEDED", "PRESENTATION_ERROR", "PARTIAL_ACCEPTED",
    "NON_ZERO_EXIT_CODE", "SEGMENTATION_FAULT", "MULTIPLE_ERROR",
    "OUTPUT_LIMIT_EXCEEDED", "FLOAT_ERROR",
})


@dataclass
class DebugOutcome:
    ok: bool
    status: str = ""                 # ACCEPTED / WRONG_ANSWER / COMPILE_ERROR / ...
    stdout: str = ""
    stderr: str = ""
    compile_log: str = ""
    time_sec: float = 0.0
    memory_bytes: int = 0
    exit_code: int = 0
    expected: str = ""
    detail: str = ""
    cases: list[dict] = field(default_factory=list)


class PtaRunner:
    """Submit / debug / poll against one authenticated session."""

    def __init__(
        self,
        client: PtaClient,
        poll_interval: float = 1.0,
        debug_timeout: float = 25.0,
        judge_timeout: float = 30.0,
        submit_interval: float = 1.2,
    ) -> None:
        self.client = client
        self.poll_interval = poll_interval
        self.debug_timeout = debug_timeout
        self.judge_timeout = judge_timeout
        self.submit_interval = submit_interval

    # --------------------------------------------------------------- helpers
    def _throttle(self) -> None:
        # Account-level pacing: every worker's PtaRunner shares one gate.
        global_submission_gate().wait(self.submit_interval)

    def _poll(
        self,
        submission_id: str,
        custom_test: bool,
        timeout: float,
        want_case: bool = True,
    ) -> JudgeResult:
        deadline = time.monotonic() + timeout
        result = JudgeResult(submission_id=submission_id)
        while True:
            result = self.client.get_submission_detail(submission_id, custom_test=custom_test)
            if result.is_final and (not want_case or result.cases or not result.compile.success):
                break
            if time.monotonic() >= deadline:
                result.timed_out = True
                break
            time.sleep(self.poll_interval)
        return result

    # ------------------------------------------------------------ online debug
    def debug(
        self,
        exam_id: str,
        problem: Problem,
        code: str,
        test_input: str,
        compiler: str = DEFAULT_COMPILER,
        expected: str = "",
        timeout: float | None = None,
    ) -> DebugOutcome:
        """Run one input on PTA's judge (not scored, not recorded in history)."""
        compiler = normalize(compiler) or DEFAULT_COMPILER
        try:
            self._throttle()
            submission_id = self.client.submit_program(
                exam_id, problem.id, code, compiler, problem.problem_type,
                test_input=test_input,
            )
            result = self._poll(
                submission_id, custom_test=True,
                timeout=timeout if timeout is not None else self.debug_timeout,
            )
        except PtaError as exc:
            return DebugOutcome(ok=False, status="ENV_ERROR", detail=str(exc))

        if result.timed_out:
            outcome = DebugOutcome(
                ok=False, status="TIMEOUT", detail="等待在线调试结果超时，请稍后重试", expected=expected,
            )
            self._record_debug(problem, compiler, code, test_input, outcome)
            return outcome

        case = next((c for c in result.cases if c.name == "custom"), None) or (result.cases[0] if result.cases else None)
        if not result.compile.success:
            outcome = DebugOutcome(
                ok=False, status="COMPILE_ERROR",
                compile_log=result.compile.log or result.compile.error,
                detail="编译失败",
                expected=expected,
            )
            self._record_debug(problem, compiler, code, test_input, outcome)
            return outcome
        if case is None:
            outcome = DebugOutcome(
                ok=False, status=result.status or "NO_RESULT",
                detail="未获取到运行结果", expected=expected,
            )
            self._record_debug(problem, compiler, code, test_input, outcome)
            return outcome

        stdout = case.stdout
        status = "AC"
        detail = ""
        if case.result not in ("NEUTRAL", "ACCEPTED", ""):
            # Execution level failure reported by the judge (RE / TLE / MLE).
            status = self._map_status(case.result, case.exceed)
            detail = case.error or case.stderr or status
        elif expected:
            if stdout.strip() != expected.strip():
                status = "WA"
                detail = f"期望输出 {expected.strip()!r}，实际输出 {stdout.strip()!r}"
        outcome = DebugOutcome(
            ok=status == "AC",
            status=status,
            stdout=stdout,
            stderr=case.stderr,
            compile_log=result.compile.log,
            time_sec=case.time_sec,
            memory_bytes=case.memory_bytes,
            exit_code=case.exit_code,
            expected=expected,
            detail=detail,
        )
        self._record_debug(problem, compiler, code, test_input, outcome)
        return outcome

    def debug_samples(
        self,
        exam_id: str,
        problem: Problem,
        code: str,
        compiler: str = DEFAULT_COMPILER,
        extra_tests: list[tuple[str, str]] | None = None,
    ) -> list[DebugOutcome]:
        """Run every statement sample (plus optional extra cases) in order."""
        cases: list[tuple[str, str]] = [(s.input, s.output) for s in problem.samples]
        cases.extend(extra_tests or [])
        outcomes: list[DebugOutcome] = []
        for test_input, expected in cases:
            outcomes.append(
                self.debug(exam_id, problem, code, test_input, compiler, expected)
            )
            # A compile error or timeout repeats for every case; stop after the first.
            if outcomes[-1].status in ("COMPILE_ERROR", "TIMEOUT", "ENV_ERROR"):
                break
        return outcomes

    @staticmethod
    def _map_status(result: str, exceed: str) -> str:
        text = (result or "").upper()
        if "COMPILE" in text:
            return "COMPILE_ERROR"
        if "RUNTIME" in text:
            return "RE"
        if "TIME_LIMIT" in text or text == "TIME" or "TIME_LIMIT" in exceed.upper():
            return "TLE"
        if "MEMORY" in text or "MEMORY_LIMIT" in exceed.upper():
            return "MLE"
        if text in ("WRONG_ANSWER", "PRESENTATION_ERROR"):
            return "WA"
        if text in ("SEGMENTATION_FAULT", "NON_ZERO_EXIT_CODE", "FLOAT_ERROR"):
            return "RE"
        return text or "RE"

    # --------------------------------------------------------------- formal
    def submit(
        self,
        exam_id: str,
        problem: Problem,
        code: str,
        compiler: str = DEFAULT_COMPILER,
        poll: bool = True,
        timeout: float | None = None,
    ) -> tuple[str, JudgeResult | None]:
        """Submit for real scoring; optionally poll until judged."""
        compiler = normalize(compiler) or DEFAULT_COMPILER
        self._throttle()
        submission_id = self.client.submit_program(
            exam_id, problem.id, code, compiler, problem.problem_type,
        )
        self._record_submission(exam_id, problem, submission_id, compiler)
        if not poll:
            return submission_id, None
        try:
            result = self._poll(
                submission_id, custom_test=False,
                timeout=timeout if timeout is not None else self.judge_timeout,
            )
        except Exception as exc:  # noqa: BLE001 - POST already succeeded; do not invite a retry
            logger.warning("提交已受理但查询判题失败 submission=%s: %s", submission_id, exc)
            return submission_id, None
        if not result.timed_out:
            self._update_submission(result)
        return submission_id, result

    def submit_objective(self, exam_id: str, problem_type: ProblemType,
                         answers: dict[str, dict]) -> None:
        self._throttle()
        self.client.submit_answers(exam_id, problem_type, answers)

    def end_exam(self, exam_id: str) -> None:
        self._throttle()
        self.client.end_exam(exam_id)

    # ----------------------------------------------------------- persistence
    @staticmethod
    def _record_debug(problem: Problem, compiler: str, code: str, test_input: str,
                      outcome: DebugOutcome) -> None:
        try:
            with connect() as conn:
                conn.execute(
                    "INSERT INTO debug_runs (problem_id, problem_set_id, compiler, code, "
                    "test_input, status, stdout, stderr, compile_log, time_sec, memory_bytes) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (problem.id, problem.problem_set_id, compiler, code, test_input,
                     outcome.status, outcome.stdout, outcome.stderr, outcome.compile_log,
                     outcome.time_sec, outcome.memory_bytes),
                )
        except Exception as exc:  # noqa: BLE001 - history must never block a debug run
            logger.warning("在线调试记录落库失败: %s", exc)

    @staticmethod
    def _record_submission(exam_id: str, problem: Problem, submission_id: str,
                           compiler: str) -> None:
        try:
            with connect() as conn:
                conn.execute(
                    "INSERT INTO submissions (id, problem_set_id, exam_id, problem_set_problem_id, "
                    "problem_type, status, compiler, submitted_at, source) "
                    "VALUES (?, ?, ?, ?, ?, 'JUDGING', ?, datetime('now', 'localtime'), 'local') "
                    "ON CONFLICT(id) DO UPDATE SET compiler=excluded.compiler",
                    (submission_id, problem.problem_set_id, exam_id, problem.id,
                     problem.problem_type.value, compiler),
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("提交记录落库失败: %s", exc)

    @staticmethod
    def _update_submission(result: JudgeResult) -> None:
        status = (result.status or "").upper()
        if status == "ACCEPTED":
            problem_status: str | None = "PROBLEM_ACCEPTED"
        elif status in _TERMINAL_FAILURES:
            problem_status = "PROBLEM_WRONG_ANSWER"
        else:
            problem_status = None
        try:
            with connect() as conn:
                conn.execute(
                    "UPDATE submissions SET status=?, score=?, time_sec=?, memory_bytes=?, "
                    "judged_at=COALESCE(NULLIF(?, ''), datetime('now', 'localtime')), "
                    "detail_json=? WHERE id=?",
                    (result.status, result.score, result.time_sec, result.memory_bytes,
                     result.judged_at, _judge_json(result), result.submission_id),
                )
                if problem_status:
                    conn.execute(
                        "UPDATE problems SET problem_status=? WHERE id=("
                        "SELECT problem_set_problem_id FROM submissions WHERE id=?)",
                        (problem_status, result.submission_id),
                    )
        except Exception as exc:  # noqa: BLE001
            logger.warning("判题结果落库失败: %s", exc)
            return
        if problem_status:
            bus.progress_changed.emit()


def _judge_json(result: JudgeResult) -> str:
    import json

    return json.dumps({
        "status": result.status,
        "score": result.score,
        "compile": result.compile.model_dump(),
        "cases": [c.model_dump() for c in result.cases],
        "public_cases": result.public_cases,
    }, ensure_ascii=False)
