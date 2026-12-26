"""Concurrent task coordinator for AI solving (bounded concurrency, queue-aware)."""

from __future__ import annotations

from PyQt6.QtCore import QObject, QRunnable, QThreadPool, pyqtSignal

from app.core.pta.models import Problem, Sample
from app.core.sandbox.win_runner import SandboxRunner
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
        problem: Problem,
        language: str = "PYTHON3",
        custom_samples: list[Sample] | None = None,
        cancelled=None,
    ) -> None:
        super().__init__()
        self.settings = settings
        self.problem = problem
        self.language = language
        self.custom_samples = custom_samples or []
        self._cancelled = cancelled or (lambda: False)
        self.signals = _SolveSignals()

    def run(self) -> None:
        if self._cancelled():
            self.signals.done.emit(
                SolveResult(self.problem.id, False, "CANCELLED", detail="已取消")
            )
            return
        self.signals.started.emit(self.problem.id)
        provider = CloudProvider(self.settings)
        try:
            runner = SandboxRunner(
                timeout_sec=self.settings.solver.sandbox_timeout_sec,
                memory_mb=self.settings.solver.sandbox_memory_mb,
            )
            loop = SolverLoop(provider, runner, self.settings.solver.max_fix_rounds)
            result = loop.solve(self.problem, self.language, self.custom_samples)
        except Exception as exc:  # noqa: BLE001 - never kill worker thread
            logger.exception("解题任务异常 problem=%s", self.problem.id)
            result = SolveResult(self.problem.id, False, "INTERNAL_ERROR", detail=str(exc))
        finally:
            provider.close()
        self.signals.done.emit(result)


class TaskCoordinator(QObject):
    task_started = pyqtSignal(str)
    task_done = pyqtSignal(object)
    batch_done = pyqtSignal(list)
    progress = pyqtSignal(int, int)

    def __init__(self, settings: Settings, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(settings.solver.ai_concurrency)
        self.queue = TaskQueue(self)
        self._results: list[SolveResult] = []
        self._pending = 0

    def solve_one(
        self,
        problem: Problem,
        language: str = "PYTHON3",
        custom_samples: list[Sample] | None = None,
    ) -> None:
        self.solve_batch([problem], language, {problem.id: custom_samples or []})

    def solve_batch(
        self,
        problems: list[Problem],
        language: str = "PYTHON3",
        custom_samples_map: dict[str, list[Sample]] | None = None,
    ) -> None:
        if not problems:
            return
        self._results = []
        self._pending = len(problems)
        self.queue.start(problems)
        self.progress.emit(0, self._pending)
        samples_map = custom_samples_map or {}
        for problem in problems:
            runnable = _SolveRunnable(
                self.settings, problem, language, samples_map.get(problem.id, []),
                cancelled=lambda pid=problem.id: self.queue.is_cancelled(pid),
            )
            runnable.signals.started.connect(self._on_task_started)
            runnable.signals.done.connect(self._on_task_done)
            self.pool.start(runnable)

    def _on_task_started(self, problem_id: str) -> None:
        self.queue.mark_running(problem_id)
        self.task_started.emit(problem_id)

    def cancel_task(self, problem_id: str) -> None:
        """Cancel a single queued problem; running ones finish their current request."""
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
