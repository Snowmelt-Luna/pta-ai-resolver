"""Problem status classification and filtering (unattempted / not full / wrong book / starred)."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.core.pta.models import Problem
from app.infra.db import connect

NON_JUDGE_STATUSES = {"SUBMITTED", "SAVED", "PENDING"}
FAIL_STATUSES = {"WRONG_ANSWER", "COMPILE_ERROR", "RUNTIME_ERROR", "TIME_LIMIT_EXCEEDED",
                 "MEMORY_LIMIT_EXCEEDED", "PARTIAL_SOLVED", "PARTIAL_ACCEPTED", "FAILED",
                 "PRESENTATION_ERROR", "OUTPUT_LIMIT_EXCEEDED", "NON_ZERO_EXIT_CODE",
                 "SEGMENTATION_FAULT", "MULTIPLE_ERROR", "FLOAT_ERROR", "WRONG_ANSWER_FORMAT"}


@dataclass
class ProblemInfo:
    last_status: str = ""
    last_score: float | None = None
    submit_count: int = 0
    ever_failed: bool = False
    submission_ids: list[str] = field(default_factory=list)


def load_problem_info_map() -> dict[str, ProblemInfo]:
    """Aggregate latest submission status and failure history for every problem."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT id, problem_set_problem_id, status, score FROM submissions "
            "ORDER BY created_at DESC, rowid DESC"
        ).fetchall()
    info_map: dict[str, ProblemInfo] = {}
    for row in rows:
        pid = row["problem_set_problem_id"]
        if not pid:
            continue
        info = info_map.setdefault(pid, ProblemInfo())
        status = str(row["status"] or "")
        if info.submit_count == 0:
            info.last_status = status
            info.last_score = row["score"]
        info.submit_count += 1
        info.submission_ids.append(str(row["id"]))
        if status in FAIL_STATUSES:
            info.ever_failed = True
    return info_map


def classify(problem: Problem, info: ProblemInfo | None) -> str:
    """Return one of: unattempted / not_full / not_accepted / accepted / wrong_book / starred."""
    if info is None or info.submit_count == 0:
        return "unattempted"
    full = problem.score or 0
    score = info.last_score
    is_accepted = info.last_status == "ACCEPTED" and (full <= 0 or score is None or score >= full - 1e-6)
    if is_accepted:
        return "accepted"
    if info.last_status in NON_JUDGE_STATUSES:
        return "not_full"
    return "not_full"


def filter_problems(
    problems: list[Problem],
    info_map: dict[str, ProblemInfo],
    key: str = "all",
    keyword: str = "",
) -> list[Problem]:
    needle = keyword.strip().lower()
    result: list[Problem] = []
    for problem in problems:
        info = info_map.get(problem.id)
        state = classify(problem, info)
        accepted = state == "accepted"
        if needle and needle not in problem.title.lower() and needle not in problem.id.lower():
            continue
        if key == "all":
            pass
        elif key == "unattempted":
            if info is not None and info.submit_count > 0:
                continue
        elif key == "not_full":
            if info is None or info.submit_count == 0 or accepted:
                continue
        elif key == "not_accepted":
            if info is None or info.last_status == "ACCEPTED":
                continue
        elif key == "accepted":
            if not accepted:
                continue
        elif key == "wrong_book":
            if not (info and info.ever_failed and info.last_status != "ACCEPTED"):
                continue
        elif key == "starred":
            if not problem.starred:
                continue
        result.append(problem)
    return result


FILTER_LABELS: list[tuple[str, str]] = [
    ("all", "全部题目"),
    ("unattempted", "未做过"),
    ("not_full", "没拿满分"),
    ("not_accepted", "未通过"),
    ("wrong_book", "错题本"),
    ("accepted", "已 AC"),
    ("starred", "已收藏"),
]
