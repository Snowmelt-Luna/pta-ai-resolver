"""Take-away exports: submission history CSV and a review-oriented wrong book."""

from __future__ import annotations

import csv
import io
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from app import __version__
from app.infra.db import connect

SUBMISSION_HEADERS = (
    "提交时间", "题目集", "题号", "题目", "状态", "得分", "语言",
    "耗时(秒)", "内存(MB)", "来源", "提交ID",
)


def _write_atomic(path: Path, text: str, encoding: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(text, encoding=encoding, newline="")
    os.replace(tmp, path)


def query_export_submissions() -> list[dict[str, Any]]:
    """All formal/local submissions (preview debug runs excluded), newest first."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT s.id, s.submitted_at, s.status, s.score, s.compiler, s.time_sec, "
            "s.memory_bytes, s.source, "
            "COALESCE(p.label, '') AS plabel, COALESCE(p.title, '') AS ptitle, "
            "COALESCE(ps.title, s.problem_set_id) AS set_title "
            "FROM submissions s "
            "LEFT JOIN problems p ON p.id = s.problem_set_problem_id "
            "LEFT JOIN problem_sets ps ON ps.id = s.problem_set_id "
            "WHERE s.is_preview = 0 "
            "ORDER BY s.submitted_at DESC, s.rowid DESC"
        ).fetchall()
    return [dict(row) for row in rows]


def _plain_number(value: float | int | None, digits: int) -> str:
    if value is None:
        return ""
    try:
        return f"{float(value):.{digits}f}".rstrip("0").rstrip(".")
    except (TypeError, ValueError):
        return ""


_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _csv_safe(value: Any) -> str:
    """Neutralise spreadsheet formula injection in remote-sourced text cells."""
    text = str(value or "")
    return "'" + text if text.startswith(_FORMULA_PREFIXES) else text


def build_submission_csv(rows: list[dict[str, Any]]) -> str:
    """Render exported rows as Excel-friendly CSV text (UTF-8 BOM added by caller)."""
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(SUBMISSION_HEADERS)
    for row in rows:
        memory = row.get("memory_bytes")
        try:
            memory_text = f"{float(memory) / 1048576:.1f}" if memory else ""
        except (TypeError, ValueError):
            memory_text = ""
        score = row.get("score")
        writer.writerow([
            _csv_safe(row.get("submitted_at") or ""),
            _csv_safe(row.get("set_title") or ""),
            _csv_safe((row.get("plabel") or "").strip()),
            _csv_safe((row.get("ptitle") or "").strip()),
            _csv_safe(row.get("status") or ""),
            _plain_number(score, 2),
            _csv_safe(row.get("compiler") or ""),
            _plain_number(row.get("time_sec"), 3),
            memory_text,
            "本机提交" if (row.get("source") or "") == "local" else "PTA 官方",
            _csv_safe(row.get("id") or ""),
        ])
    return out.getvalue()


def export_submissions_csv(path: str | Path) -> int:
    rows = query_export_submissions()
    _write_atomic(Path(path), build_submission_csv(rows), encoding="utf-8-sig")
    return len(rows)


def query_wrong_problems() -> list[dict[str, Any]]:
    """Problems currently marked wrong on PTA, with their latest local draft."""
    with connect() as conn:
        rows = conn.execute(
            "SELECT p.id, p.problem_set_id, p.label, p.title, p.problem_type, p.score, "
            "COALESCE(ps.title, p.problem_set_id) AS set_title, "
            "COALESCE(d.code, '') AS draft_code, COALESCE(d.compiler, '') AS draft_compiler "
            "FROM problems p "
            "LEFT JOIN problem_sets ps ON ps.id = p.problem_set_id "
            "LEFT JOIN drafts d ON d.problem_id = p.id "
            "WHERE p.problem_status = 'PROBLEM_WRONG_ANSWER' "
            "ORDER BY set_title, p.order_index, p.label, p.id"
        ).fetchall()
    return [dict(row) for row in rows]


def _inline(text: str) -> str:
    return " ".join(str(text or "").split())


def build_wrong_book_markdown(
    rows: list[dict[str, Any]],
    exported_at: datetime | None = None,
    version: str = __version__,
) -> str:
    """Render a compact review sheet grouped by problem set, preserving drafts."""
    stamp = (exported_at or datetime.now()).strftime("%Y-%m-%d %H:%M")
    lines = [
        "# PTA 错题本",
        "",
        f"> 导出自 PTA AI Resolver v{version} · {stamp} · 共 {len(rows)} 题",
        "> 仅包含 PTA 当前状态为「未通过」的题目；代码块来自本机草稿，可能为空。",
        "",
    ]
    if not rows:
        lines.append("当前没有状态为「未通过」的题目。")
        return "\n".join(lines) + "\n"

    last_set = None
    for row in rows:
        set_title = _inline(row.get("set_title") or row.get("problem_set_id") or "未分类题目集")
        if set_title != last_set:
            lines.extend([f"## {set_title}", ""])
            last_set = set_title
        label = _inline(row.get("label") or "")
        title = _inline(row.get("title") or "（无标题）")
        heading = f"{label} {title}".strip()
        lines.append(f"### {heading}")
        meta = []
        try:
            score = float(row.get("score") or 0)
        except (TypeError, ValueError):
            score = 0.0
        if score:
            meta.append(f"分值 {score:g}")
        problem_type = str(row.get("problem_type") or "")
        if problem_type:
            meta.append(f"题型 {problem_type}")
        if meta:
            lines.extend([" · ".join(meta), ""])
        draft = str(row.get("draft_code") or "").rstrip()
        if draft:
            compiler = str(row.get("draft_compiler") or "").strip()
            lines.append(f"本机草稿{f'（{compiler}）' if compiler else ''}：")
            backtick_runs = [len(match.group(0)) for match in re.finditer(r"`+", draft)]
            fence = "`" * max(3, (max(backtick_runs) if backtick_runs else 0) + 1)
            lines.extend([f"{fence}text", draft, fence, ""])
    return "\n".join(lines).rstrip() + "\n"


def export_wrong_book_markdown(path: str | Path) -> int:
    rows = query_wrong_problems()
    _write_atomic(Path(path), build_wrong_book_markdown(rows), encoding="utf-8")
    return len(rows)
