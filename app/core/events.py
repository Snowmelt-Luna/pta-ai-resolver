"""Global Qt signal bus for decoupling UI and background workers."""

from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal


class EventBus(QObject):
    log_emitted = pyqtSignal(str, str)          # (level, message)
    status_changed = pyqtSignal(str)            # human-readable status text
    task_progress = pyqtSignal(int, int, str)   # (done, total, detail)
    session_changed = pyqtSignal(bool)          # logged in?
    logout_requested = pyqtSignal()             # user clicked sign out
    problem_sets_loaded = pyqtSignal(list)      # cached/remote problem sets
    progress_changed = pyqtSignal()             # submissions / answers / cache changed
    error_occurred = pyqtSignal(str)            # user-facing error

    def log(self, level: str, message: str) -> None:
        self.log_emitted.emit(level, message)


bus = EventBus()
