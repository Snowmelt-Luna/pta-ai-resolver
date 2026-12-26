"""Fire-and-forget background tasks whose callbacks run on the UI thread."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import QObject, QRunnable, QThreadPool, pyqtSignal

from app.infra.errors import report_exception
from app.infra.logger import logger


class _Signals(QObject):
    done = pyqtSignal(object)
    failed = pyqtSignal(str)


class _Task(QRunnable):
    def __init__(self, fn: Callable[[], Any]) -> None:
        super().__init__()
        self.fn = fn
        self.signals = _Signals()
        self.setAutoDelete(False)  # Python keeps it alive until the callback fires

    def run(self) -> None:  # noqa: D401 - QRunnable entry
        try:
            result = self.fn()
        except Exception as exc:  # noqa: BLE001 - delivered to the UI thread
            logger.exception("后台任务失败: %s", exc)
            self.signals.failed.emit(str(exc))
            return
        self.signals.done.emit(result)


_active: set[_Task] = set()
_pool: QThreadPool | None = None


def _thread_pool() -> QThreadPool:
    global _pool
    if _pool is None:
        _pool = QThreadPool()
        _pool.setMaxThreadCount(8)
    return _pool


def run_async(
    fn: Callable[[], Any],
    on_done: Callable[[Any], None] | None = None,
    on_error: Callable[[str], None] | None = None,
) -> _Task:
    """Run ``fn`` on a worker thread; deliver its result/error on the UI thread."""
    task = _Task(fn)
    _active.add(task)

    def finish(callback: Callable[[Any], None] | None, value: Any) -> None:
        _active.discard(task)
        if callback is None:
            return
        try:
            callback(value)
        except Exception as exc:  # noqa: BLE001 - a UI callback bug must not kill the loop
            report_exception(exc, "后台任务回调")

    task.signals.done.connect(lambda result: finish(on_done, result))
    task.signals.failed.connect(lambda message: finish(on_error, message))
    _thread_pool().start(task)
    return task
