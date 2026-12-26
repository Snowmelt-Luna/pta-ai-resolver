"""Per problem-set completion progress, shared by every page that shows it.

A single aggregation keeps the dashboard, the statistics chart and the problem
list header in sync: whenever a submission is recorded or judged, the
submitter emits ``bus.progress_changed`` and every surface recomputes from the
same source instead of keeping its own copy.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.pta.status import ProblemInfo, load_problem_info_map
from app.infra.db import connect


@dataclass
class SetProgress:
    problem_set_id: str
    title: str
    total: int = 0
    attempted: int = 0
    accepted: int = 0
    wrong: int = 0
    earned: float = 0.0
    max_score: float = 0.0

    @property
    def percent(self) -> float:
        return self.accepted / self.total if self.total else 0.0

    @property
    def is_complete(self) -> bool:
        return self.total > 0 and self.accepted >= self.total

    @property
    def score_percent(self) -> float:
        return self.earned / self.max_score if self.max_score else 0.0


def _is_accepted(info: ProblemInfo | None, full_score: float) -> bool:
    if info is None or info.submit_count == 0 or info.last_status != "ACCEPTED":
        return False
    if full_score <= 0 or info.last_score is None:
        return True
    return info.last_score >= full_score - 1e-6


def load_set_progress(info_map: dict[str, ProblemInfo] | None = None) -> list[SetProgress]:
    """Aggregate completion per problem set using the latest submission per problem."""
    info_map = info_map if info_map is not None else load_problem_info_map()
    with connect() as conn:
        sets = conn.execute(
            "SELECT id, title FROM problem_sets ORDER BY cached_at DESC"
        ).fetchall()
        rows = conn.execute(
            "SELECT id, problem_set_id, score FROM problems"
        ).fetchall()

    progress: dict[str, SetProgress] = {
        str(row["id"]): SetProgress(str(row["id"]), row["title"] or str(row["id"]))
        for row in sets
    }
    for row in rows:
        psid = str(row["problem_set_id"])
        item = progress.get(psid)
        if item is None:
            # Problems cached without a matching problem_sets row still count.
            item = SetProgress(psid, psid)
            progress[psid] = item
        full = float(row["score"] or 0)
        info = info_map.get(str(row["id"]))
        item.total += 1
        item.max_score += full
        if info is not None and info.submit_count:
            item.attempted += 1
            if info.last_score is not None:
                item.earned += max(0.0, min(float(info.last_score), full)) if full else float(info.last_score)
            if _is_accepted(info, full):
                item.accepted += 1
            elif info.ever_failed:
                item.wrong += 1
    return list(progress.values())


def progress_for(problem_set_id: str, info_map: dict[str, ProblemInfo] | None = None) -> SetProgress:
    """Completion for one problem set (returns an empty progress object if unknown)."""
    for item in load_set_progress(info_map):
        if item.problem_set_id == problem_set_id:
            return item
    return SetProgress(problem_set_id, problem_set_id)


def overall_progress(items: list[SetProgress] | None = None) -> SetProgress:
    """Totals across every cached problem set."""
    items = items if items is not None else load_set_progress()
    total = SetProgress("__all__", "全部题目集")
    for item in items:
        total.total += item.total
        total.attempted += item.attempted
        total.accepted += item.accepted
        total.wrong += item.wrong
        total.earned += item.earned
        total.max_score += item.max_score
    return total
