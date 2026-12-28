"""Concurrent AI solving coordinator: bounded pool + queue state + PTA online debug.

Each task owns its own authenticated session (cookies copied from the keeper)
and its own PTA client, so verification runs on the platform judge without
sharing mutable HTTP state across threads.  All clients share the process-wide
PTA rate limiter (see ``app.core.pta.rate_limit``).
"""

from __future__ import annotations

from PyQt6.QtCore import QObject, QRunnable, QThreadPool, pyqtSignal

from app.core.pta.client import PtaClient
from app.core.pta.compilers import DEFAULT_COMPILER, normalize
from app.core.pta.models import OBJECTIVE_TYPES, Problem
from app.core.pta.runner import PtaRunner
from app.core.pta.session import SessionKeeper
from app.core.solver.loop import SolveResult, SolverLoop
from app.core.solver.provider import CloudProvider
from app.core.task_queue import TaskQueue
from app.infra.config import Settings
from app.infra.logger import logger


class _SolveSignals(QObject):
    started = pyqtSignal(str)
    done = pyqtSignal(object)


class _SolveRunnable(QRunnable):
    def __init__(
        self,
        settings: Settings,
        cookies: list[dict[str, str]] | dict[str, str],
        exam_id: str,
        problem: Problem,
        compiler: str = DEFAULT_COMPILER,
        extra_tests: list[tuple[str, str]] | None = None,
        cancelled=None,
        previous_code: str = "",
        feedback: list[str] | None = None,
    ) -> None:
        super().__init__()
        # Keep the QRunnable alive until the queued `done` signal has been delivered.
        self.setAutoDelete(False)
        self.settings = settings
        if isinstance(cookies, dict):
            self.cookie_records = [
                {"name": str(k), "value": str(v), "domain": "pintia.cn", "path": "/"}
                for k, v in cookies.items()
            ]
        else:
            self.cookie_records = [dict(record) for record in cookies if isinstance(record, dict)]
        self.exam_id = exam_id
        self.problem = problem
        self.compiler = compiler
        self.extra_tests = extra_tests or []
        self._cancelled = cancelled or (lambda: False)
        self._previous_code = previous_code
        self._feedback = feedback or []
        self.signals = _SolveSignals()

    def run(self) -> None:  # noqa: D401 - QRunnable entry
        if self._cancelled():
            self.signals.done.emit(
                SolveResult(self.problem.id, False, "CANCELLED", detail="已取消", compiler=self.compiler)
            )
            return
        self.signals.started.emit(self.problem.id)
        provider: CloudProvider | None = None
        session: SessionKeeper | None = None
        result = SolveResult(
            self.problem.id, False, "INTERNAL_ERROR", detail="任务未正常完成", compiler=self.compiler
        )
        try:
            provider = CloudProvider(self.settings)
            session = SessionKeeper(self.settings)
            session.set_cookie_records(self.cookie_records, persist=False)
            client = PtaClient(session)
            runner = PtaRunner(
                client,
                poll_interval=self.settings.solver.debug_poll_interval,
                debug_timeout=self.settings.solver.debug_timeout_sec,
                submit_interval=self.settings.pta.submit_interval_sec,
            )
            loop = SolverLoop(provider, runner, self.settings.solver.max_fix_rounds)
            if self._previous_code or self._feedback:
                result = loop.repair(
                    self.exam_id, self.problem, self._previous_code, self._feedback,
                    self.compiler, self.extra_tests,
                )
            else:
                result = loop.solve(
                    self.exam_id, self.problem, self.compiler, self.extra_tests,
                )
            if result.ok and not self._cancelled():
                result = self._apply_opt_in_side_effects(runner, result)
        except Exception as exc:  # noqa: BLE001 - never kill the worker thread
            logger.exception("解题任务异常 problem=%s", self.problem.id)
            result = SolveResult(
                self.problem.id, False, "INTERNAL_ERROR", detail=str(exc), compiler=self.compiler
            )
        finally:
            if provider is not None:
                try:
                    provider.close()
                except Exception as exc:  # noqa: BLE001
                    logger.warning("关闭模型客户端失败: %s", exc)
            if session is not None:
                try:
                    session.client.close()
                except Exception as exc:  # noqa: BLE001
                    logger.warning("关闭 PTA 会话失败: %s", exc)
        self.signals.done.emit(result)

    def _apply_opt_in_side_effects(self, runner: PtaRunner, result: SolveResult) -> SolveResult:
        """Opt-in online writes; all disabled by default so nothing changes silently."""
        automation = self.settings.automation
        if (
            self.problem.problem_type in OBJECTIVE_TYPES
            and automation.auto_write_objective
            and result.payload
        ):
            try:
                runner.submit_objective(self.exam_id, self.problem.problem_type, {self.problem.id: result.payload})
                result.status = "OBJECTIVE_SAVED"
                result.detail = "答案已写入 PTA（客观题交卷前无法自查对错）"
            except Exception as exc:  # noqa: BLE001
                result.ok = False
                result.status = "OBJECTIVE_WRITE_FAILED"
                result.detail = f"答案写入 PTA 失败：{exc}"
            return result

        if (
            self.problem.problem_type not in OBJECTIVE_TYPES
            and result.status == "AC"
            and result.code
            and automation.auto_submit_programming
        ):
            try:
                _, judged = runner.submit(
                    self.exam_id, self.problem, result.code, result.compiler
                )
            except Exception as exc:  # noqa: BLE001
                result.status = "SUBMIT_FAILED"
                result.detail = f"样例通过，但自动提交失败：{exc}"
                return result
            if judged is None or judged.timed_out:
                result.status = "AC_SUBMITTED"
                result.detail = "样例通过，已提交到 PTA，判题结果尚未返回（可在记录页查看）"
            else:
                status = (judged.status or "").upper()
                result.ok = status == "ACCEPTED"
                result.status = status or "SUBMITTED"
                result.detail = (
                    "已提交并通过 PTA 全部评测" if result.ok
                    else f"已提交但 PTA 判题未通过：{result.detail or status}"
                )
        return result


class TaskCoordinator(QObject):
    task_started = pyqtSignal(str)
    task_done = pyqtSignal(object)
    batch_done = pyqtSignal(list)
    progress = pyqtSignal(int, int)

    def __init__(self, settings: Settings, session: SessionKeeper, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.session = session
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(settings.solver.ai_concurrency)
        self.queue = TaskQueue(self)
        self._results: list[SolveResult] = []
        self._pending = 0
        self._runnables: dict[str, _SolveRunnable] = {}

    def solve_one(
        self,
        exam_id: str,
        problem: Problem,
        compiler: str = DEFAULT_COMPILER,
        extra_tests: list[tuple[str, str]] | None = None,
    ) -> None:
        self.solve_batch(exam_id, [problem], compiler, {problem.id: extra_tests or []})

    def repair_one(
        self,
        exam_id: str,
        problem: Problem,
        previous_code: str,
        feedback: list[str],
        compiler: str = DEFAULT_COMPILER,
    ) -> None:
        """Re-solve a single problem using judge feedback and existing code."""
        if self.queue.active() or not exam_id:
            logger.warning("无法发起反馈修复：队列忙或缺少 exam_id")
            return
        target = normalize(problem.compiler) or normalize(compiler) or DEFAULT_COMPILER
        self._results = []
        self._pending = 1
        self._runnables.clear()
        self.queue.start([problem])
        self.progress.emit(0, 1)
        runnable = _SolveRunnable(
            self.settings, [dict(record) for record in self.session.cookie_records],
            exam_id, problem, target,
            cancelled=lambda pid=problem.id: self.queue.is_cancelled(pid),
            previous_code=previous_code, feedback=list(feedback),
        )
        self._runnables[problem.id] = runnable
        runnable.signals.started.connect(self._on_task_started)
        runnable.signals.done.connect(self._on_task_done)
        self.pool.start(runnable)

    def solve_batch(
        self,
        exam_id: str,
        problems: list[Problem],
        compiler: str = DEFAULT_COMPILER,
        extra_tests_map: dict[str, list[tuple[str, str]]] | None = None,
    ) -> None:
        if not problems:
            return
        if self.queue.active():
            logger.warning("上一批解题尚未结束，忽略新的批量请求")
            return
        if not exam_id:
            logger.warning("缺少 exam_id，无法进行在线验证")
            return
        self._results = []
        self._pending = len(problems)
        self._runnables.clear()
        self.queue.start(problems)
        self.progress.emit(0, self._pending)
        extras = extra_tests_map or {}
        cookie_records = [dict(record) for record in self.session.cookie_records]
        for problem in problems:
            target = normalize(problem.compiler) or normalize(compiler) or DEFAULT_COMPILER
            runnable = _SolveRunnable(
                self.settings, cookie_records, exam_id, problem, target,
                extras.get(problem.id, []),
                cancelled=lambda pid=problem.id: self.queue.is_cancelled(pid),
            )
            self._runnables[problem.id] = runnable
            runnable.signals.started.connect(self._on_task_started)
            runnable.signals.done.connect(self._on_task_done)
            self.pool.start(runnable)

    def _on_task_started(self, problem_id: str) -> None:
        self.queue.mark_running(problem_id)
        self.task_started.emit(problem_id)

    def cancel_task(self, problem_id: str) -> None:
        self.queue.cancel(problem_id)

    def cancel_all(self) -> None:
        self.queue.cancel_all()

    def _on_task_done(self, result: SolveResult) -> None:
        self._runnables.pop(result.problem_id, None)
        self._results.append(result)
        self._pending -= 1
        self.queue.mark_done(
            result.problem_id, result.status, result.detail, result.attempts, ok=result.ok
        )
        if not result.ok:
            logger.warning("解题失败 problem=%s status=%s detail=%s", result.problem_id, result.status, result.detail)
        self.task_done.emit(result)
        self.progress.emit(len(self._results), len(self._results) + self._pending)
        if self._pending <= 0:
            finished = list(self._results)
            ok_count = sum(1 for item in finished if item.ok)
            logger.info("批量解题完成：%d/%d 成功", ok_count, len(finished))
            self.batch_done.emit(finished)

    def stop(self) -> None:
        self.cancel_all()
        # Let queued runnables observe the cancellation flag and emit done; pool.clear()
        # would silently drop them and leave the coordinator pending forever.
        self.pool.waitForDone(5000)
