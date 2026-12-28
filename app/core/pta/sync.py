"""Synchronisation between PTA and the local cache, plus progress aggregation.

Progress comes from the platform's own ``exam-problem-status`` map
(``PROBLEM_ACCEPTED`` / ``PROBLEM_WRONG_ANSWER`` / ``PROBLEM_NO_ANSWER``) which
is authoritative and needs one request per problem set, instead of being
derived from a local submission table.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from app.core.pta.client import ProblemStore, PtaClient, PtaError
from app.core.pta.compilers import sort_codes
from app.core.pta.models import Problem, ProblemSet
from app.core.pta.rate_limit import global_limiter
from app.infra.db import connect
from app.infra.logger import logger


@dataclass
class SetProgress:
    problem_set_id: str
    title: str
    total: int = 0
    accepted: int = 0
    wrong: int = 0
    unanswered: int = 0

    @property
    def attempted(self) -> int:
        return self.accepted + self.wrong

    @property
    def percent(self) -> float:
        return self.accepted / self.total if self.total else 0.0

    @property
    def is_complete(self) -> bool:
        return self.total > 0 and self.accepted >= self.total


@dataclass
class SyncReport:
    sets: int = 0
    problems: int = 0
    statuses: int = 0
    submissions: int = 0
    errors: list[str] = field(default_factory=list)
    failed_sets: list[dict[str, str]] = field(default_factory=list)


def record_failure(report: SyncReport, item: ProblemSet, stage: str, exc: Exception) -> None:
    """Record one set-level failure without aborting the whole sync."""
    message = str(exc)
    logger.warning("同步题目集 %s %s失败: %s", item.id, stage, message)
    report.errors.append(f"{item.title}: {message}")
    report.failed_sets.append({"id": item.id, "title": item.title, "stage": stage, "reason": message})


def sync_one_set(
    client: PtaClient,
    item: ProblemSet,
    user_id: str,
    report: SyncReport,
    fetch_problems: bool,
    progress: Callable[[str], None] | None = None,
) -> None:
    """Sync problems/statuses and my submissions for one set, with a 429 cooldown retry."""
    name = (item.title or item.id)[:18]

    def _attempt(stage: str, fn: Callable[[], int]) -> int:
        try:
            return fn()
        except PtaError as exc:
            if exc.code == "RATE_LIMITED":
                cooldown = min(global_limiter().cooldown_remaining() + 0.5, 20.0)
                if cooldown > 0:
                    if progress:
                        progress(f"限频冷却 {cooldown:.0f}s · {name}")
                    import time
                    time.sleep(cooldown)
                try:
                    return fn()
                except Exception as retry_exc:  # noqa: BLE001
                    record_failure(report, item, stage, retry_exc)
                    return 0
            record_failure(report, item, stage, exc)
            return 0
        except Exception as exc:  # noqa: BLE001
            record_failure(report, item, stage, exc)
            return 0

    if fetch_problems:
        if progress:
            progress(f"同步题目集：{name}")
        report.problems += _attempt("题目", lambda: len(sync_problems(client, item.id)))
        report.statuses += sum(1 for p in ProblemStore.load_problems(item.id) if p.problem_status)
    else:
        report.statuses += _attempt("状态", lambda: refresh_statuses(client, item.id))
    if user_id:
        report.submissions += _attempt(
            "提交记录", lambda: sync_submissions(client, item.id, user_id)
        )


def sync_problem_sets(client: PtaClient) -> list[ProblemSet]:
    """List my problem sets and merge in per-set metadata (compilers, permission, totals)."""
    sets = client.list_problem_sets()
    existing = {item.id: item for item in ProblemStore.load_problem_sets()}
    for item in sets:
        try:
            meta = client.get_problem_set_meta(item.id)
        except Exception as exc:  # noqa: BLE001 - one bad set must not abort the sync
            logger.warning("读取题目集 %s 元信息失败: %s", item.id, exc)
            continue
        item.exam_id = meta["exam_id"] or item.exam_id
        item.status = meta["status"] or item.status
        item.permission = meta["permission"]
        item.compilers = sort_codes(meta["compilers"])
        item.enable_custom_test = meta["enable_custom_test"]
        item.scoring_rule = meta["scoring_rule"] or item.scoring_rule
        item.exam_ended = meta["exam_ended"]
        item.end_at = meta["exam_end_at"] or item.end_at
        item.start_at = meta["exam_start_at"] or item.start_at
        item.manageable = item.manageable
        try:
            summaries = client.get_summaries(item.id)
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取题目集 %s 统计失败: %s", item.id, exc)
            summaries = None
            previous = existing.get(item.id)
            if previous is not None:
                # A transient stats failure must not zero an already-known set.
                item.total_problems = previous.total_problems
                item.total_score = previous.total_score
        if summaries is not None:
            item.total_problems = int(sum(s["total"] for s in summaries.values()))
            item.total_score = float(sum(s["total_score"] for s in summaries.values()))
        ProblemStore.save_problem_set(item)
    return sets


def sync_problems(client: PtaClient, problem_set_id: str, with_status: bool = True) -> list[Problem]:
    """Fetch every supported problem of a set and apply the whole-set status map."""
    problems = client.fetch_all_problems(problem_set_id)
    existing_status = {
        problem.id: problem.problem_status
        for problem in ProblemStore.load_problems(problem_set_id)
    }
    if with_status:
        try:
            statuses = client.get_problem_status(problem_set_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取题目集 %s 做题状态失败: %s", problem_set_id, exc)
            statuses = {}
        for problem in problems:
            # Preserve cached statuses when the status endpoint omits/fails on a problem.
            problem.problem_status = statuses.get(
                problem.id,
                existing_status.get(problem.id, problem.problem_status),
            )
    ProblemStore.save_problems(problems)
    return problems


def refresh_statuses(client: PtaClient, problem_set_id: str) -> int:
    """Refresh only the status column using one request."""
    statuses = client.get_problem_status(problem_set_id)
    return ProblemStore.update_statuses(problem_set_id, statuses)


def sync_submissions(client: PtaClient, problem_set_id: str, user_id: str) -> int:
    """Pull the signed-in user's full submission history for one set into SQLite."""
    submissions = client.list_my_submissions(problem_set_id, user_id)
    if not submissions:
        return 0
    with connect() as conn:
        conn.executemany(
            """
            INSERT INTO submissions
                (id, problem_set_id, problem_set_problem_id, problem_type, status, score,
                 compiler, time_sec, memory_bytes, submitted_at, judged_at, is_preview, source)
            VALUES (:id, :problem_set_id, :problem_set_problem_id, :problem_type, :status, :score,
                    :compiler, :time_sec, :memory_bytes, :submitted_at, :judged_at, :is_preview, 'pta')
            ON CONFLICT(id) DO UPDATE SET
                problem_set_id=excluded.problem_set_id,
                problem_set_problem_id=excluded.problem_set_problem_id,
                problem_type=excluded.problem_type,
                status=excluded.status,
                score=excluded.score,
                compiler=excluded.compiler,
                time_sec=excluded.time_sec,
                memory_bytes=excluded.memory_bytes,
                submitted_at=excluded.submitted_at,
                judged_at=excluded.judged_at,
                is_preview=excluded.is_preview
            """,
            [
                {
                    "id": s.id, "problem_set_id": problem_set_id,
                    "problem_set_problem_id": s.problem_set_problem_id,
                    "problem_type": s.problem_type.value, "status": s.status,
                    "score": s.score, "compiler": s.compiler,
                    "time_sec": s.time_sec, "memory_bytes": s.memory_bytes,
                    "submitted_at": s.submitted_at, "judged_at": s.judged_at,
                    "is_preview": 1 if s.is_preview else 0,
                }
                for s in submissions
            ],
        )
    return len(submissions)


def sync_all(client: PtaClient, fetch_problems: bool = True) -> SyncReport:
    """Full sync: problem sets, problems + statuses, and my submission history."""
    report = SyncReport()
    try:
        user_id = client.current_user_id()
    except Exception as exc:  # noqa: BLE001
        user_id = ""
        report.errors.append(f"读取当前用户失败: {exc}")

    sets = sync_problem_sets(client)
    report.sets = len(sets)
    for item in sets:
        sync_one_set(client, item, user_id, report, fetch_problems)
    return report


# --- local progress ---------------------------------------------------------
def load_progress(problem_set_id: str) -> SetProgress:
    with connect() as conn:
        ps = conn.execute(
            "SELECT id, title FROM problem_sets WHERE id=?", (problem_set_id,)
        ).fetchone()
        rows = conn.execute(
            "SELECT problem_status FROM problems WHERE problem_set_id=?", (problem_set_id,)
        ).fetchall()
    progress = SetProgress(problem_set_id, (ps["title"] if ps else "") or problem_set_id)
    for row in rows:
        status = str(row["problem_status"] or "")
        progress.total += 1
        if status == "PROBLEM_ACCEPTED":
            progress.accepted += 1
        elif status == "PROBLEM_WRONG_ANSWER":
            progress.wrong += 1
        else:
            progress.unanswered += 1
    return progress


def load_all_progress() -> list[SetProgress]:
    with connect() as conn:
        sets = conn.execute("SELECT id FROM problem_sets ORDER BY cached_at DESC").fetchall()
    return [load_progress(str(row["id"])) for row in sets]


def overall_progress(items: list[SetProgress]) -> SetProgress:
    total = SetProgress("__all__", "全部")
    for item in items:
        total.total += item.total
        total.accepted += item.accepted
        total.wrong += item.wrong
        total.unanswered += item.unanswered
    return total


def filter_problems(
    problems: list[Problem],
    key: str = "all",
    keyword: str = "",
    draft_ids: set[str] | None = None,
) -> list[Problem]:
    """Filter by platform status; keys mirror the UI chips."""
    needle = keyword.strip().lower()
    result: list[Problem] = []
    for problem in problems:
        status = problem.problem_status
        if needle and needle not in problem.title.lower() and needle not in problem.label.lower() and needle not in problem.id:
            continue
        if key == "accepted" and status != "PROBLEM_ACCEPTED":
            continue
        if key == "wrong" and status != "PROBLEM_WRONG_ANSWER":
            continue
        if key == "unanswered" and status not in ("PROBLEM_NO_ANSWER", "", "NO_PROBLEM_STATUS"):
            continue
        if key == "starred" and not problem.starred:
            continue
        if key == "drafts" and problem.id not in (draft_ids or set()):
            continue
        result.append(problem)
    return result


FILTERS: list[tuple[str, str]] = [
    ("all", "全部"),
    ("unanswered", "未作答"),
    ("wrong", "未通过"),
    ("accepted", "已通过"),
    ("drafts", "有草稿"),
    ("starred", "已收藏"),
]
