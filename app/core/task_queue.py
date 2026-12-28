"""In-memory task queue state for batch solving / submitting."""

from __future__ import annotations

from dataclasses import dataclass

from PyQt6.QtCore import QObject, pyqtSignal

from app.core.pta.models import Problem


@dataclass
class QueueEntry:
    problem_id: str
    title: str
    state: str = "queued"      # queued / running / done / failed / cancelled
    status: str = ""           # SolveResult.status
    detail: str = ""
    attempts: int = 0


class TaskQueue(QObject):
    """Observable queue shared between the coordinator and the UI."""

    changed = pyqtSignal()
    entry_finished = pyqtSignal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._entries: dict[str, QueueEntry] = {}
        self._order: list[str] = []
        self._cancelled: set[str] = set()

    def start(self, problems: list[Problem]) -> None:
        self._entries.clear()
        self._order.clear()
        self._cancelled.clear()
        for problem in problems:
            self._entries[problem.id] = QueueEntry(problem.id, problem.title or problem.id)
            self._order.append(problem.id)
        self.changed.emit()

    def entries(self) -> list[QueueEntry]:
        return [self._entries[pid] for pid in self._order if pid in self._entries]

    def get(self, problem_id: str) -> QueueEntry | None:
        return self._entries.get(problem_id)

    def is_cancelled(self, problem_id: str) -> bool:
        return problem_id in self._cancelled

    def mark_running(self, problem_id: str) -> None:
        entry = self._entries.get(problem_id)
        if entry is not None and entry.state == "queued":
            entry.state = "running"
            self.changed.emit()

    def mark_done(
        self, problem_id: str, status: str, detail: str = "", attempts: int = 0,
        ok: bool | None = None,
    ) -> None:
        entry = self._entries.get(problem_id)
        if entry is None:
            return
        if problem_id in self._cancelled:
            entry.state = "cancelled"
        elif ok is not None:
            entry.state = "done" if ok else "failed"
        elif status in ("AC", "GENERATED", "UNVERIFIED", "ACCEPTED", "AC_SUBMITTED", "OBJECTIVE_SAVED"):
            entry.state = "done"
        else:
            entry.state = "failed"
        entry.status = status
        entry.detail = detail
        entry.attempts = attempts
        self.changed.emit()
        self.entry_finished.emit(problem_id)

    def cancel(self, problem_id: str) -> None:
        self._cancelled.add(problem_id)
        entry = self._entries.get(problem_id)
        if entry is not None and entry.state == "queued":
            entry.state = "cancelled"
        self.changed.emit()

    def cancel_all(self) -> None:
        for entry in self.entries():
            if entry.state in ("queued", "running"):
                self._cancelled.add(entry.problem_id)
                if entry.state == "queued":
                    entry.state = "cancelled"
        self.changed.emit()

    def active(self) -> bool:
        return any(e.state in ("queued", "running") for e in self.entries())

    def counts(self) -> tuple[int, int, int]:
        """Return (finished, total, running)."""
        entries = self.entries()
        finished = sum(1 for e in entries if e.state in ("done", "failed", "cancelled"))
        running = sum(1 for e in entries if e.state == "running")
        return finished, len(entries), running
