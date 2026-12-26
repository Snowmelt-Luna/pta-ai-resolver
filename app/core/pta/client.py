"""Read-only PTA protocol client: problem sets, problem parsing and SQLite caching."""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from typing import Any, Iterable

from app.core.pta.models import Problem, ProblemSet, ProblemType, Sample, SUPPORTED_TYPES
from app.core.pta.session import SessionKeeper
from app.infra.db import connect
from app.infra.logger import logger

CHOICE_LABELS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"

_FENCED_SAMPLE_RE = re.compile(
    r"(?:输入样例|样例输入|Sample\s+Input)\s*\d*\s*[:：]?\s*\n"
    r"(?:```[a-zA-Z]*\s*\n)?(.*?)\n?\s*```\s*\n?\s*"
    r"(?:###\s*)?(?:输出样例|样例输出|Sample\s+Output)\s*\d*\s*[:：]?\s*\n"
    r"(?:```[a-zA-Z]*\s*\n)?(.*?)(?=\n?\s*```|\n\s*(?:###\s*)?(?:输入样例|样例输入|输出样例|样例输出|提示|说明|Sample\s+)|$)",
    re.IGNORECASE | re.DOTALL,
)
_PLAIN_SAMPLE_RE = re.compile(
    r"(?:输入样例|样例输入|Sample\s+Input)\s*[:：]?\s*\n(.*?)\n\s*"
    r"(?:输出样例|样例输出|Sample\s+Output)\s*[:：]?\s*\n(.*?)(?=\n\s*(?:输入样例|样例输入|输出样例|样例输出|提示|说明|Sample\s+)|$)",
    re.IGNORECASE | re.DOTALL,
)
_COMMENT_PAREN_RE = re.compile(r"[（(][^）)]*(?:[=＝]|[\u4e00-\u9fff])[^）)]*[）)]")


def clean_sample_text(text: str) -> str:
    """Strip inline explanatory annotations such as '(repeat=2)' or '（说明）' from PTA samples."""
    lines: list[str] = []
    for line in (text or "").splitlines():
        cleaned = _COMMENT_PAREN_RE.sub("", line).rstrip()
        if cleaned.strip():
            lines.append(cleaned)
    return "\n".join(lines)


def _unwrap(payload: Any) -> Any:
    if isinstance(payload, dict) and "data" in payload:
        return payload["data"]
    return payload


def _as_list(payload: Any, *keys: str) -> list[dict[str, Any]]:
    value = _unwrap(payload)
    for _ in range(3):
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
        if isinstance(value, dict):
            for key in keys:
                if key in value and isinstance(value[key], (list, dict)):
                    value = value[key]
                    break
            else:
                return []
        else:
            return []
    return []


def _walk(obj: Any) -> Iterable[Any]:
    if isinstance(obj, dict):
        yield obj
        for value in obj.values():
            yield from _walk(value)
    elif isinstance(obj, list):
        for item in obj:
            yield from _walk(item)


def find_choices(config: dict[str, Any]) -> list[tuple[str, str]]:
    """Find choice options in problemConfig.*Config.choices."""
    for node in _walk(config):
        choices = node.get("choices")
        if isinstance(choices, list) and choices:
            result: list[tuple[str, str]] = []
            for idx, item in enumerate(choices):
                label = CHOICE_LABELS[idx] if idx < len(CHOICE_LABELS) else str(idx + 1)
                if isinstance(item, dict):
                    label = str(item.get("label") or item.get("option") or label).strip()
                    text = str(item.get("content") or item.get("text") or item.get("value") or "").strip()
                else:
                    text = str(item).strip()
                if text:
                    result.append((label, text))
            if result:
                return result
    return []


def ensure_choices(content: str, config: dict[str, Any]) -> str:
    """Append A./B./... options when content only holds the question stem."""
    if not config or re.search(r"(?m)^\s*A[\.、\)]", content):
        return content
    choices = find_choices(config)
    if not choices:
        return content
    lines = "\n".join(f"{label}. {text}" for label, text in choices)
    return f"{content.rstrip()}\n\n{lines}"


def extract_samples(content: str, config: dict[str, Any]) -> list[Sample]:
    """Extract samples from problemConfig first, then from the problem statement."""
    samples: list[Sample] = []

    for node in _walk(config):
        raw_samples = (
            node.get("exampleTestDatas")
            or node.get("samples")
            or node.get("sampleList")
        )
        if isinstance(raw_samples, list) and raw_samples:
            for item in raw_samples:
                if not isinstance(item, dict):
                    continue
                inp = item.get("input") or item.get("sampleInput") or item.get("stdin") or ""
                out = item.get("output") or item.get("sampleOutput") or item.get("stdout") or ""
                if str(inp) or str(out):
                    samples.append(Sample(input=str(inp).rstrip("\n"), output=str(out).rstrip("\n")))
            if samples:
                return _cleaned_samples(samples)
        inp = node.get("sampleInput") or node.get("stdin")
        out = node.get("sampleOutput") or node.get("stdout")
        if inp is not None or out is not None:
            samples.append(Sample(input=str(inp or "").rstrip("\n"), output=str(out or "").rstrip("\n")))
            return _cleaned_samples(samples)

    for pattern in (_FENCED_SAMPLE_RE, _PLAIN_SAMPLE_RE):
        for match in pattern.finditer(content or ""):
            samples.append(Sample(input=match.group(1).strip(), output=match.group(2).strip()))
        if samples:
            break
    return _cleaned_samples(samples)


def _cleaned_samples(samples: list[Sample]) -> list[Sample]:
    return [
        Sample(input=clean_sample_text(s.input), output=clean_sample_text(s.output))
        for s in samples
    ]


def extract_title(content: str) -> str:
    for line in (content or "").splitlines():
        text = line.strip()
        if text:
            return re.sub(r"^\d+[-.、]\s*", "", text)[:120]
    return ""


class PtaClient:
    def __init__(self, session: SessionKeeper) -> None:
        self.session = session

    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        resp = self.session.client.get(path, params=params)
        resp.raise_for_status()
        try:
            return resp.json()
        except ValueError as exc:
            logger.warning("接口返回非 JSON: %s %s", path, resp.status_code)
            raise RuntimeError(f"接口返回非 JSON（{resp.status_code}）: {path}") from exc

    def list_problem_sets(self, limit: int = 100, only_active: bool = True) -> list[dict[str, Any]]:
        # filter is mandatory: empty string for all, or {"endAtAfter":"<UTC ISO>"} for active sets
        time_point = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        flt = json.dumps({"endAtAfter": time_point}, separators=(",", ":")) if only_active else ""
        data = self._get(
            "/api/problem-sets",
            params={"filter": flt, "limit": limit, "order_by": "END_AT", "asc": "true"},
        )
        payload = _unwrap(data) if isinstance(data, dict) else {}
        exam_ids = payload.get("examIdByProblemSetId") or {} if isinstance(payload, dict) else {}
        sets = _as_list(data, "problemSets", "list", "records")
        for item in sets:
            if "examId" not in item and item.get("id") in exam_ids:
                item["examId"] = exam_ids[item["id"]]
        return sets

    def get_problem_set_exams(self, problem_set_id: str) -> dict[str, Any]:
        data = _unwrap(self._get(f"/api/problem-sets/{problem_set_id}/exams"))
        return data if isinstance(data, dict) else {}

    def get_problem_summaries(self, problem_set_id: str) -> dict[str, int]:
        data = _unwrap(self._get(f"/api/problem-sets/{problem_set_id}/problem-summaries"))
        summaries = data.get("summaries", {}) if isinstance(data, dict) else {}
        if not isinstance(summaries, dict):
            return {}
        return {
            str(ptype): int((info or {}).get("total", 0)) if isinstance(info, dict) else int(info)
            for ptype, info in summaries.items()
        }

    def list_exam_problems(
        self,
        problem_set_id: str,
        exam_id: str | None = None,
        problem_type: ProblemType | None = None,
    ) -> list[Problem]:
        params: dict[str, Any] = {}
        if problem_type:
            params["problem_type"] = problem_type.value
        raw = self._get(f"/api/problem-sets/{problem_set_id}/exam-problems", params=params)
        items = _as_list(raw, "problemSetProblems", "problems", "examProblems", "list")
        return [
            self.parse_problem(item, problem_set_id, problem_type, index)
            for index, item in enumerate(items)
        ]

    def fetch_exam_problems(self, problem_set_id: str) -> list[Problem]:
        """Fetch all supported types using summaries to verify completeness."""
        summaries = self.get_problem_summaries(problem_set_id)
        problems: list[Problem] = []
        for name, expected_total in summaries.items():
            try:
                ptype = ProblemType(name)
            except ValueError:
                continue
            if ptype not in SUPPORTED_TYPES:
                continue
            fetched = self.list_exam_problems(problem_set_id, problem_type=ptype)
            if expected_total and len(fetched) != expected_total:
                logger.warning(
                    "题目集 %s 题型 %s 数量不一致：期望 %d，实际 %d",
                    problem_set_id, name, expected_total, len(fetched),
                )
            problems.extend(fetched)
        self.cache_problems(problems)
        return problems

    @staticmethod
    def parse_problem(
        raw: dict[str, Any],
        problem_set_id: str,
        fallback_type: ProblemType | None = None,
        order_index: int = 0,
    ) -> Problem:
        type_value = str(raw.get("problemType") or raw.get("type") or "")
        try:
            problem_type = ProblemType(type_value)
        except ValueError:
            problem_type = fallback_type or ProblemType.PROGRAMMING
        content = str(raw.get("content") or "")
        config = raw.get("problemConfig") or raw.get("config") or {}
        if not isinstance(config, dict):
            config = {}
        problem_id = str(
            raw.get("problemSetProblemId")
            or raw.get("id")
            or raw.get("problemId")
            or f"{problem_set_id}-{order_index}"
        )
        return Problem(
            id=problem_id,
            problem_set_id=problem_set_id,
            problem_type=problem_type,
            order_index=int(raw.get("orderIndex") or raw.get("index") or order_index),
            title=str(raw.get("title") or extract_title(content)),
            content=ensure_choices(content, config),
            config=config,
            samples=extract_samples(content, config),
            score=float(raw.get("score") or 0),
        )

    @staticmethod
    def cache_problem_sets(sets: list[dict[str, Any]]) -> None:
        with connect() as conn:
            conn.executemany(
                """
                INSERT INTO problem_sets (id, title, exam_id, course, end_at)
                VALUES (:id, :title, :exam_id, :course, :end_at)
                ON CONFLICT(id) DO UPDATE SET
                    title=excluded.title, exam_id=excluded.exam_id,
                    course=excluded.course, end_at=excluded.end_at,
                    cached_at=datetime('now')
                """,
                [
                    {
                        "id": str(item.get("id") or item.get("problemSetId") or ""),
                        "title": str(item.get("title") or item.get("name") or ""),
                        "exam_id": str(item.get("examId") or "") or None,
                        "course": str(item.get("courseName") or item.get("course") or ""),
                        "end_at": str(item.get("endAt") or "") or None,
                    }
                    for item in sets
                    if item.get("id") or item.get("problemSetId")
                ],
            )

    @staticmethod
    def cache_problems(problems: list[Problem]) -> None:
        with connect() as conn:
            conn.executemany(
                """
                INSERT INTO problems
                    (id, problem_set_id, problem_type, order_index, title, content, config_json, samples_json, score)
                VALUES (:id, :problem_set_id, :problem_type, :order_index, :title, :content, :config_json, :samples_json, :score)
                ON CONFLICT(id) DO UPDATE SET
                    problem_type=excluded.problem_type, order_index=excluded.order_index,
                    title=excluded.title, content=excluded.content,
                    config_json=excluded.config_json, samples_json=excluded.samples_json,
                    score=excluded.score
                """,
                [
                    {
                        "id": p.id,
                        "problem_set_id": p.problem_set_id,
                        "problem_type": p.problem_type.value,
                        "order_index": p.order_index,
                        "title": p.title,
                        "content": p.content,
                        "config_json": json.dumps(p.config, ensure_ascii=False),
                        "samples_json": json.dumps([s.model_dump() for s in p.samples], ensure_ascii=False),
                        "score": p.score,
                    }
                    for p in problems
                ],
            )

    @staticmethod
    def load_cached_problems(problem_set_id: str) -> list[Problem]:
        with connect() as conn:
            rows = conn.execute(
                "SELECT * FROM problems WHERE problem_set_id=? ORDER BY order_index",
                (problem_set_id,),
            ).fetchall()
        result: list[Problem] = []
        for row in rows:
            try:
                result.append(
                    Problem(
                        id=row["id"],
                        problem_set_id=row["problem_set_id"],
                        problem_type=ProblemType(row["problem_type"]),
                        order_index=row["order_index"],
                        title=row["title"],
                        content=row["content"],
                        config=json.loads(row["config_json"] or "{}"),
                        samples=[Sample(**s) for s in json.loads(row["samples_json"] or "[]")],
                        score=float(row["score"] or 0),
                        starred=bool(row["starred"]),
                    )
                )
            except (ValueError, sqlite3.Error, TypeError):
                logger.warning("跳过损坏的题目缓存 id=%s", row["id"])
        return result

    @staticmethod
    def set_starred(problem_id: str, starred: bool) -> None:
        with connect() as conn:
            conn.execute(
                "UPDATE problems SET starred=? WHERE id=?",
                (1 if starred else 0, problem_id),
            )

    @staticmethod
    def get_custom_tests(problem_id: str) -> list[Sample]:
        with connect() as conn:
            rows = conn.execute(
                "SELECT input, output FROM custom_tests WHERE problem_id=? ORDER BY id",
                (problem_id,),
            ).fetchall()
        return [Sample(input=row["input"], output=row["output"]) for row in rows]

    @staticmethod
    def add_custom_test(problem_id: str, input_text: str, output_text: str) -> None:
        with connect() as conn:
            conn.execute(
                "INSERT INTO custom_tests (problem_id, input, output) VALUES (?, ?, ?)",
                (problem_id, input_text, output_text),
            )

    @staticmethod
    def delete_custom_test(test_id: int) -> None:
        with connect() as conn:
            conn.execute("DELETE FROM custom_tests WHERE id=?", (test_id,))

    @staticmethod
    def custom_test_rows(problem_id: str) -> list[dict[str, Any]]:
        with connect() as conn:
            rows = conn.execute(
                "SELECT id, input, output FROM custom_tests WHERE problem_id=? ORDER BY id",
                (problem_id,),
            ).fetchall()
        return [dict(row) for row in rows]
