"""User-authored custom test cases persisted separately from synced statements."""

from __future__ import annotations

from app.core.pta.models import Sample
from app.infra.db import connect


def load_custom_samples(problem_id: str) -> list[Sample]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT input, output FROM custom_samples WHERE problem_id=? ORDER BY seq",
            (problem_id,),
        ).fetchall()
    return [Sample(input=str(r["input"] or ""), output=str(r["output"] or "")) for r in rows]


def save_custom_sample(problem_id: str, input_text: str, output_text: str = "") -> None:
    with connect() as conn:
        row = conn.execute(
            "SELECT COALESCE(MAX(seq), -1) + 1 AS nxt FROM custom_samples WHERE problem_id=?",
            (problem_id,),
        ).fetchone()
        seq = int(row["nxt"]) if row else 0
        conn.execute(
            "INSERT INTO custom_samples (problem_id, seq, input, output, updated_at) "
            "VALUES (?, ?, ?, ?, datetime('now'))",
            (problem_id, seq, input_text.rstrip("\n"), output_text.rstrip("\n")),
        )


def delete_custom_sample(problem_id: str, seq: int) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM custom_samples WHERE problem_id=? AND seq=?", (problem_id, seq))


def draft_problem_ids() -> set[str]:
    with connect() as conn:
        rows = conn.execute("SELECT problem_id FROM drafts WHERE length(code) > 0").fetchall()
    return {str(r["problem_id"]) for r in rows}


def clear_accepted_drafts() -> int:
    """Remove drafts for problems already accepted on PTA; return removed count."""
    with connect() as conn:
        cur = conn.execute(
            "DELETE FROM drafts WHERE problem_id IN ("
            "SELECT id FROM problems WHERE problem_status='PROBLEM_ACCEPTED')"
        )
        return cur.rowcount
