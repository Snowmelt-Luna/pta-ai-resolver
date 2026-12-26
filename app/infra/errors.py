"""Process-wide exception capture with a UI-friendly bridge.

Unhandled exceptions from the GUI thread (``sys.excepthook``) and from worker
threads (``threading.excepthook``) are logged, de-duplicated and forwarded to a
handler through a Qt signal so the handler always runs on the UI thread.
"""

from __future__ import annotations

import sys
import threading
import time
import traceback
from collections import deque
from collections.abc import Callable

from PyQt6.QtCore import QObject, pyqtSignal

from app.infra.logger import logger


def describe_exception(exc_type, exc, tb) -> tuple[str, str]:
    """Return ``(short summary, full traceback)`` for an exception triple."""
    text = str(exc).strip()
    name = getattr(exc_type, "__name__", "Exception")
    summary = f"{name}: {text}" if text else name
    detail = "".join(traceback.format_exception(exc_type, exc, tb))
    return summary, detail


class _ErrorBridge(QObject):
    captured = pyqtSignal(str, str)  # (summary, traceback)


_bridge: _ErrorBridge | None = None
_recent: deque[tuple[float, str]] = deque(maxlen=16)
_original_sys_hook = sys.excepthook
_original_thread_hook = threading.excepthook
_installed = False


def _deduplicated(summary: str, window_sec: float = 4.0) -> bool:
    """True when the same error was already reported moments ago."""
    now = time.monotonic()
    for moment, text in reversed(_recent):
        if now - moment > window_sec:
            break
        if text == summary:
            return True
    _recent.append((now, summary))
    return False


def _emit(summary: str, detail: str) -> None:
    bridge = _bridge
    if bridge is None:
        return
    try:
        bridge.captured.emit(summary, detail)
    except RuntimeError:
        # The receiving QObject was already destroyed during shutdown.
        logger.error("异常处理器不可用，已记录日志: %s", summary)


def _handle_sys(exc_type, exc, tb) -> None:
    if issubclass(exc_type, KeyboardInterrupt):
        _original_sys_hook(exc_type, exc, tb)
        return
    summary, detail = describe_exception(exc_type, exc, tb)
    if _deduplicated(summary):
        logger.warning("重复异常已折叠: %s", summary)
        return
    logger.error("未捕获异常: %s\n%s", summary, detail)
    _emit(summary, detail)


def _handle_thread(args: threading.ExceptHookArgs) -> None:
    if args.exc_type is SystemExit:
        return
    summary, detail = describe_exception(args.exc_type, args.exc_value, args.exc_traceback)
    thread_name = getattr(args.thread, "name", "thread")
    if _deduplicated(summary):
        logger.warning("重复线程异常已折叠 [%s]: %s", thread_name, summary)
        return
    logger.error("线程 %s 未捕获异常: %s\n%s", thread_name, summary, detail)
    _emit(summary, f"[thread: {thread_name}]\n{detail}")


def install_exception_hooks(handler: Callable[[str, str], None]) -> _ErrorBridge:
    """Route unhandled exceptions to ``handler(summary, traceback)`` on the UI thread.

    A Qt queued connection is used, so calling this before the event loop starts
    still delivers the signal once the loop is running.
    """
    global _bridge, _installed
    if _bridge is not None:
        try:
            _bridge.captured.disconnect()
        except (TypeError, RuntimeError):
            pass
        _bridge.deleteLater()
    bridge = _ErrorBridge()
    bridge.captured.connect(handler)
    _bridge = bridge
    sys.excepthook = _handle_sys
    threading.excepthook = _handle_thread
    _installed = True
    return bridge


def uninstall_exception_hooks() -> None:
    """Restore the original hooks (used by tests)."""
    global _bridge, _installed
    sys.excepthook = _original_sys_hook
    threading.excepthook = _original_thread_hook
    if _bridge is not None:
        try:
            _bridge.captured.disconnect()
        except (TypeError, RuntimeError):
            pass
        _bridge.deleteLater()
    _bridge = None
    _installed = False


def hooks_installed() -> bool:
    return _installed


def report_exception(exc: BaseException, context: str = "") -> str:
    """Log an exception caught outside an exception hook and forward it to the UI."""
    summary, detail = describe_exception(type(exc), exc, exc.__traceback__)
    prefix = f"[{context}] " if context else ""
    logger.error("异常%s: %s\n%s", f"（{context}）" if context else "", summary, detail)
    _emit(summary, f"{prefix}{detail}".strip())
    return summary


__all__ = [
    "describe_exception",
    "hooks_installed",
    "install_exception_hooks",
    "report_exception",
    "uninstall_exception_hooks",
]
