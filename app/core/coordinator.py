"""Concurrent AI solving coordinator: bounded pool + queue state + PTA online debug.

Each task owns its own authenticated session (cookies copied from the keeper)
and its own PTA client, so verification runs on the platform judge without
sharing mutable HTTP state across threads.
"""

from __future__ import annotations

from PyQt6.QtCore import QObject, QRunnable, QThreadPool, pyqtSignal

from app.core.pta.client import PtaClient
from app.core.pta.compilers import DEFAULT_COMPILER, normalize
from app.core.pta.models import Problem, Sample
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
        cookies: dict[str, str],
        exam_id: str,
        problem: Problem,
        compiler: str = DEFAULT_COMPILER,
        extra_tests: list[tuple[str, str]] | None = None,
        cancelled=None,
    ) -> None:
        super().__init__()
        self.settings = settings
        self.cookies = dict(cookies)
        self.exam_id = exam_id
        self.problem = problem
        self.compiler = compiler
        self.extra_tests = extra_tests or []
        self._cancelled = cancelled or (lambda: False)
        self.signals = _SolveSignals()

    def run(self) -> None:
        if self._cancelled():
            self.signals.done.emit(
                SolveResult(self.problem.id, False, "CANCELLED", detail="已取消", compiler=self.compiler)
            )
            return
        self.signals.started.emit(self.problem.id)
        provider = CloudProvider(self.settings)
        session = SessionKeeper(self.settings)
        try:
            session.set_cookies(self.cookies, persist=False)
            client = PtaClient(session)
            runner = PtaRunner(
                client,
                poll_interval=self.settings.solver.debug_poll_interval,
                debug_timeout=self.settings.solver.debug_timeout_sec,
                submit_interval=self.settings.pta.submit_interval_sec,
            )
            loop = SolverLoop(provider, runner, self.settings.solver.max_fix_rounds)
            result = loop.solve(
                self.exam_id, self.problem, self.compiler, self.extra_tests,
            )
        except Exception as exc:  # noqa: BLE001 - never kill the worker thread
            logger.exception("解题任务异常 problem=%s", self.problem.id)
            result = SolveResult(
                self.problem.id, False, "INTERNAL_ERROR", detail=str(exc), compiler=self.compiler
            )
        finally:
            provider.close()
            session.client.close()
        self.signals.done.emit(result)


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

    def solve_one(
        self,
        exam_id: str,
        problem: Problem,
        compiler: str = DEFAULT_COMPILER,
        extra_tests: list[tuple[str, str]] | None = None,
    ) -> None:
        self.solve_batch(exam_id, [problem], compiler, {problem.id: extra_tests or []})

    def solve_batch(
        self,
        exam_id: str,
        problems: list[Problem],
        compiler: str = DEFAULT_COMPILER,
        extra_tests_map: dict[str, list[tuple[str, str]]] | None = None,
    ) -> None:
        if not problems:
            return
        if not exam_id:
            logger.warning("缺少 exam_id，无法进行在线验证")
            return
        self._results = []
        self._pending = len(problems)
        self.queue.start(problems)
        self.progress.emit(0, self._pending)
        extras = extra_tests_map or {}
        cookies = dict(self.session.cookies)
        for problem in problems:
            target = normalize(problem.compiler) or normalize(compiler) or DEFAULT_COMPILER
            runnable = _SolveRunnable(
                self.settings, cookies, exam_id, problem, target,
                extras.get(problem.id, []),
                cancelled=lambda pid=problem.id: self.queue.is_cancelled(pid),
            )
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
        self._results.append(result)
        self._pending -= 1
        self.queue.mark_done(result.problem_id, result.status, result.detail, result.attempts)
        self.task_done.emit(result)
        self.progress.emit(len(self._results), len(self._results) + self._pending)
        if self._pending <= 0:
            finished = list(self._results)
            ok_count = sum(1 for item in finished if item.ok)
            logger.info("批量解题完成：%d/%d 成功", ok_count, len(finished))
            self.batch_done.emit(finished)

    def stop(self) -> None:
        self.cancel_all()
        self.pool.clear()
        self.pool.waitForDone(5000)
