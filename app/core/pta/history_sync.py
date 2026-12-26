"""Sync the signed-in user's official PTA submissions into the local database.

PTA exposes ``GET /api/problem-sets/{psid}/submissions`` with a mandatory
``filter`` JSON; passing ``{"userId": "<me>"}`` returns only the current
user's submission history (newest first, paged with ``before``). Pulling that
list is what makes every progress number reflect the real account state
instead of only submissions made by this tool.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import httpx

from app.core.events import bus
from app.infra.logger import logger

_PAGE_LIMIT = 100
_MAX_PAGES = 20


def _local_timestamp(value: str) -> str:
    """Convert PTA's ISO-8601 UTC ``submitAt`` into a local 'YYYY-MM-DD HH:MM:SS'."""
    text = (value or "").strip()
    if not text:
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        stamp = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return stamp.astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return text[:19].replace("T", " ")


def fetch_my_user_id(client: httpx.Client, passport_api_url: str) -> str:
    """Return the signed-in user's id from passport /api/u/current."""
    try:
        resp = client.get(
            f"{passport_api_url.rstrip('/')}/api/u/current",
            headers={"Accept": "application/json;charset=UTF-8"},
        )
    except httpx.HTTPError as exc:
        logger.warning("获取当前用户失败: %s", exc)
        return ""
    if resp.status_code != 200:
        return ""
    try:
        payload = resp.json()
    except ValueError:
        return ""
    user = payload.get("user") if isinstance(payload, dict) else None
    return str(user.get("id") or "") if isinstance(user, dict) else ""


def fetch_problem_set_submissions(
    client: httpx.Client,
    problem_set_id: str,
    user_id: str,
) -> list[dict]:
    """Fetch every submission of ``user_id`` inside one problem set."""
    flt = json.dumps({"userId": user_id}, separators=(",", ":"))
    collected: list[dict] = []
    before: str | None = None
    for _ in range(_MAX_PAGES):
        params: dict[str, object] = {"limit": _PAGE_LIMIT, "filter": flt}
        if before:
            params["before"] = before
        try:
            resp = client.get(f"/api/problem-sets/{problem_set_id}/submissions", params=params)
            resp.raise_for_status()
            payload = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("拉取题目集 %s 的官方提交记录失败: %s", problem_set_id, exc)
            break
        items = payload.get("submissions") or []
        if not isinstance(items, list) or not items:
            break
        collected.extend(item for item in items if isinstance(item, dict))
        if not payload.get("hasBefore"):
            break
        before = str(items[-1].get("id") or "")
        if not before:
            break
    return collected


def upsert_official_submissions(
    problem_set_id: str,
    exam_id: str,
    submissions: list[dict],
) -> int:
    """Merge official records into the local submissions table; returns rows touched."""
    if not submissions:
        return 0
    from app.infra.db import connect

    rows = []
    for item in submissions:
        sub_id = str(item.get("id") or "")
        problem_id = str(item.get("problemSetProblemId") or "")
        if not sub_id or not problem_id:
            continue
        detail = {
            "source": "pta",
            "compiler": item.get("compiler"),
            "time": item.get("time"),
            "memory": item.get("memory"),
            "submitAt": item.get("submitAt"),
            "judgeAt": item.get("judgeAt"),
        }
        rows.append({
            "id": sub_id,
            "exam_id": exam_id or "",
            "problem_set_problem_id": problem_id,
            "problem_type": str(item.get("problemType") or "PROGRAMMING"),
            "status": str(item.get("status") or ""),
            "score": item.get("score"),
            "detail_json": json.dumps(detail, ensure_ascii=False, default=str),
            "created_at": _local_timestamp(str(item.get("submitAt") or "")),
        })
    if not rows:
        return 0
    with connect() as conn:
        conn.executemany(
            """
            INSERT INTO submissions
                (id, exam_id, problem_set_problem_id, problem_type, status, score, detail_json, created_at)
            VALUES (:id, :exam_id, :problem_set_problem_id, :problem_type, :status, :score, :detail_json, :created_at)
            ON CONFLICT(id) DO UPDATE SET
                problem_set_problem_id=excluded.problem_set_problem_id,
                problem_type=excluded.problem_type,
                status=excluded.status,
                score=excluded.score,
                detail_json=excluded.detail_json,
                created_at=excluded.created_at
            """,
            rows,
        )
    return len(rows)


def sync_all(client: httpx.Client, passport_api_url: str, exam_by_set: dict[str, str]) -> int:
    """Pull official submissions for every cached problem set."""
    user_id = fetch_my_user_id(client, passport_api_url)
    if not user_id:
        logger.info("无法确定当前用户，跳过官方提交记录同步")
        return 0
    total = 0
    for psid, exam_id in exam_by_set.items():
        records = fetch_problem_set_submissions(client, psid, user_id)
        total += upsert_official_submissions(psid, exam_id, records)
    if total:
        logger.info("已同步官方提交记录 %d 条", total)
        bus.progress_changed.emit()
    return total
