"""Concurrent task coordinator for AI solving (bounded concurrency, serial PTA later)."""

from __future__ import annotations

from PyQt6.QtCore import QObject, QRunnable, QThreadPool, pyqtSignal

from app.core.pta.models import Problem
from app.core.sandbox.win_runner import SandboxRunner
from app.core.solver.loop import SolveResult, SolverLoop
from app.core.solver.provider import CloudProvider
from app.infra.config import Settings
from app.infra.logger import logger


class _SolveSignals(QObject):
    started = pyqtSignal(str)
    done = pyqtSignal(object)


class _SolveRunnable(QRunnable):
    def __init__(self, settings: Settings, problem: Problem) -> None:
        super().__init__()
        self.settings = settings
        self.problem = problem
        self.signals = _SolveSignals()

    def run(self) -> None:
        self.signals.started.emit(self.problem.id)
        provider = CloudProvider(self.settings)
        try:
            runner = SandboxRunner(
                timeout_sec=self.settings.solver.sandbox_timeout_sec,
                memory_mb=self.settings.solver.sandbox_memory_mb,
            )
            loop = SolverLoop(provider, runner, self.settings.solver.max_fix_rounds)
            result = loop.solve(self.problem)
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

    def __init__(self, settings: Settings, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(settings.solver.ai_concurrency)
        self._results: list[SolveResult] = []
        self._pending = 0

    def solve_one(self, problem: Problem) -> None:
        self.solve_batch([problem])

    def solve_batch(self, problems: list[Problem]) -> None:
        if not problems:
            return
        self._results = []
        self._pending = len(problems)
        for problem in problems:
            runnable = _SolveRunnable(self.settings, problem)
            runnable.signals.started.connect(self.task_started.emit)
            runnable.signals.done.connect(self._on_task_done)
            self.pool.start(runnable)

    def _on_task_done(self, result: SolveResult) -> None:
        self._results.append(result)
        self._pending -= 1
        self.task_done.emit(result)
        if self._pending <= 0:
            finished = list(self._results)
            ok_count = sum(1 for item in finished if item.ok)
            logger.info("批量解题完成：%d/%d 成功", ok_count, len(finished))
            self.batch_done.emit(finished)

    def stop(self) -> None:
        self.pool.clear()
        self.pool.waitForDone(5000)
