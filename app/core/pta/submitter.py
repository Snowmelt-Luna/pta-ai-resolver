"""Serial PTA submitter with objective upsert, per-problem programming submit and hand-in gate."""

from __future__ import annotations

import json
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from app.core.events import bus
from app.core.pta.models import DETAIL_KEYS, OBJECTIVE_TYPES, Problem, ProblemType
from app.core.pta.session import SessionKeeper
from app.core.solver.loop import SolveResult
from app.infra.config import Settings
from app.infra.db import connect
from app.infra.logger import logger


class ConfirmationRequired(Exception):
    """Raised when hand-in requires explicit user confirmation."""


@dataclass
class SubmitOutcome:
    problem_type: ProblemType
    ok: bool
    submission_ids: list[str] = field(default_factory=list)
    detail: str = ""


class Submitter:
    def __init__(self, session: SessionKeeper, settings: Settings) -> None:
        self.session = session
        self.settings = settings
        self._lock = threading.Lock()
        self._last_submit = 0.0

    def _throttle(self) -> None:
        interval = self.settings.pta.submit_interval_sec
        with self._lock:
            wait = interval - (time.monotonic() - self._last_submit)
            if wait > 0:
                time.sleep(wait)
            self._last_submit = time.monotonic()

    def _post(self, exam_id: str, problem_type: ProblemType, details: list[dict[str, Any]]) -> dict[str, Any]:
        self._throttle()
        body = {"problemType": problem_type.value, "details": details}
        resp = self.session.client.post(f"/api/exams/{exam_id}/exam-submissions", json=body)
        if resp.status_code >= 400:
            logger.warning("提交失败 status=%s body=%s", resp.status_code, resp.text[:300])
            raise RuntimeError(f"提交返回 {resp.status_code}: {resp.text[:200]}")
        try:
            return resp.json()
        except ValueError as exc:
            raise RuntimeError(f"提交返回非 JSON（{resp.status_code}）") from exc

    def submit_programming(self, exam_id: str, problem: Problem, payload: dict[str, Any]) -> SubmitOutcome:
        detail_key = DETAIL_KEYS[ProblemType.PROGRAMMING]
        detail = {
            "problemId": "0",
            "problemSetProblemId": problem.id,
            detail_key: {
                "program": payload.get("program", ""),
                "compiler": payload.get("compiler", "PYTHON3"),
            },
        }
        try:
            data = self._post(exam_id, ProblemType.PROGRAMMING, [detail])
        except RuntimeError as exc:
            return SubmitOutcome(ProblemType.PROGRAMMING, False, detail=str(exc))
        submission_id = self._extract_submission_id(data)
        self._record_submission(
            exam_id, submission_id or uuid.uuid4().hex, problem.id,
            ProblemType.PROGRAMMING, "SUBMITTED", data,
        )
        return SubmitOutcome(
            ProblemType.PROGRAMMING, True,
            submission_ids=[submission_id] if submission_id else [],
            detail="编程题已提交，约 1 秒出判题结果",
        )

    def submit_objective_batch(
        self,
        exam_id: str,
        problem_type: ProblemType,
        answers: dict[str, dict[str, Any]],
    ) -> SubmitOutcome:
        if problem_type not in OBJECTIVE_TYPES:
            raise ValueError(f"非客观题类型: {problem_type}")
        detail_key = DETAIL_KEYS[problem_type]
        details = [
            {"problemId": "0", "problemSetProblemId": pid, detail_key: payload}
            for pid, payload in answers.items()
        ]
        if not details:
            return SubmitOutcome(problem_type, False, detail="无答案可提交")
        try:
            self._post(exam_id, problem_type, details)
        except RuntimeError as exc:
            return SubmitOutcome(problem_type, False, detail=str(exc))
        for pid in answers:
            self._record_submission(
                exam_id, uuid.uuid4().hex, pid, problem_type, "SAVED", {"objectiveUpsert": True}
            )
        return SubmitOutcome(
            problem_type, True,
            detail=f"已整卷提交 {len(details)} 道 {problem_type.value}（交卷前不返回对错）",
        )

    @staticmethod
    def _record_submission(
        exam_id: str,
        submission_id: str,
        problem_id: str,
        problem_type: ProblemType,
        status: str,
        detail: Any,
    ) -> None:
        try:
            with connect() as conn:
                conn.execute(
                    """
                    INSERT INTO submissions
                        (id, exam_id, problem_set_problem_id, problem_type, status, detail_json)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        status=excluded.status, detail_json=excluded.detail_json
                    """,
                    (
                        submission_id, exam_id, problem_id, problem_type.value, status,
                        json.dumps(detail, ensure_ascii=False, default=str),
                    ),
                )
        except Exception as exc:  # noqa: BLE001 - persistence failure must not block submission
            logger.warning("提交记录落库失败: %s", exc)
            return
        bus.progress_changed.emit()

    @staticmethod
    def _extract_submission_id(data: Any) -> str:
        if isinstance(data, dict):
            payload = data.get("data", data)
            if isinstance(payload, dict):
                for key in ("id", "submissionId", "submission_id"):
                    if payload.get(key):
                        return str(payload[key])
                first = payload.get("submissions")
                if isinstance(first, list) and first and isinstance(first[0], dict):
                    return str(first[0].get("id") or first[0].get("submissionId") or "")
        return ""

    def get_submission_detail(self, exam_id: str, submission_id: str) -> dict[str, Any]:
        resp = self.session.client.get(f"/api/exams/{exam_id}/submissions/{submission_id}")
        resp.raise_for_status()
        data = resp.json()
        payload = data.get("data", data) if isinstance(data, dict) else {}
        # PTA wraps judging info under "submission"
        status = payload.get("submission", payload) if isinstance(payload, dict) else {}
        if not isinstance(status, dict):
            return {}
        result: dict[str, Any] = {
            "submission_id": submission_id,
            "status": status.get("status"),
            "score": status.get("score"),
            "submitAt": status.get("submitAt"),
            "cases": [],
            "failing": [],
        }
        for content in status.get("judgeResponseContents") or []:
            prog = content.get("programmingJudgeResponseContent") or {}
            for cid, case in (prog.get("testcaseJudgeResults") or {}).items():
                if not isinstance(case, dict):
                    continue
                entry = {
                    "case": cid,
                    "result": case.get("result"),
                    "score": case.get("testcaseScore"),
                    "time_ms": round((case.get("time") or 0) * 1000),
                }
                result["cases"].append(entry)
                if entry["result"] != "ACCEPTED":
                    result["failing"].append({
                        **entry,
                        "stdout": str(case.get("stdout") or "")[:200],
                        "stderr": str(case.get("stderr") or "")[:200],
                        "error": str(case.get("error") or "")[:200],
                    })
        return result

    def poll_judge(
        self,
        exam_id: str,
        submission_id: str,
        max_wait_sec: float = 8.0,
        interval: float = 1.0,
    ) -> dict[str, Any]:
        """Poll until a final judge status is available, then persist the result."""
        deadline = time.monotonic() + max_wait_sec
        detail: dict[str, Any] = {}
        while True:
            detail = self.get_submission_detail(exam_id, submission_id)
            if detail.get("status") not in (None, "", "WAITING", "JUDGING", "PENDING"):
                break
            if time.monotonic() >= deadline:
                break
            time.sleep(interval)
        self._record_judge_result(submission_id, detail)
        return detail

    @staticmethod
    def _record_judge_result(submission_id: str, detail: dict[str, Any]) -> None:
        try:
            with connect() as conn:
                conn.execute(
                    "UPDATE submissions SET status=?, score=?, detail_json=? WHERE id=?",
                    (
                        str(detail.get("status") or "UNKNOWN"),
                        detail.get("score"),
                        json.dumps(detail, ensure_ascii=False, default=str),
                        submission_id,
                    ),
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("判题结果落库失败: %s", exc)
            return
        bus.progress_changed.emit()

    @staticmethod
    def build_judge_feedback(detail: dict[str, Any], max_cases: int = 3) -> list[str]:
        lines = [
            f"PTA 判题失败用例 {item.get('case')} [{item.get('result')}]："
            f"实际输出={item.get('stdout')!r} 错误={(item.get('stderr') or item.get('error'))!r}"
            for item in (detail.get("failing") or [])[:max_cases]
        ]
        return lines or ["PTA 判题未通过，请检查边界条件与输出格式。"]

    def submit_solved(
        self,
        exam_id: str,
        problems: list[Problem],
        results: list[SolveResult],
    ) -> list[SubmitOutcome]:
        """Submit verified results: objective grouped by type (upsert), programming one by one."""
        by_id = {p.id: p for p in problems}
        objective_groups: dict[ProblemType, dict[str, dict[str, Any]]] = {}
        outcomes: list[SubmitOutcome] = []

        for result in results:
            if not result.ok or not result.payload:
                continue
            problem = by_id.get(result.problem_id)
            if problem is None:
                continue
            if problem.problem_type in OBJECTIVE_TYPES:
                objective_groups.setdefault(problem.problem_type, {})[problem.id] = result.payload
            elif problem.problem_type == ProblemType.PROGRAMMING:
                outcome = self.submit_programming(exam_id, problem, result.payload)
                outcomes.append(outcome)
                bus.status_changed.emit(f"编程题 {problem.title}：{outcome.detail}")

        for ptype, answers in objective_groups.items():
            outcome = self.submit_objective_batch(exam_id, ptype, answers)
            outcomes.append(outcome)
            bus.status_changed.emit(outcome.detail)

        return outcomes

    def end_exam(self, exam_id: str, *, force_confirm: bool = False) -> None:
        """Hand-in gate: exam hand-in is irreversible and objective answers cannot be checked beforehand."""
        if not force_confirm:
            if self.settings.automation.exam_confirm_required or self.settings.automation.mode == "semi":
                raise ConfirmationRequired("交卷后客观题无法修改，请在界面确认后再交卷")
        self._throttle()
        resp = self.session.client.put(f"/api/exams/{exam_id}/end")
        if resp.status_code >= 400:
            raise RuntimeError(f"交卷失败 {resp.status_code}: {resp.text[:200]}")
        logger.info("已交卷 exam_id=%s", exam_id)
        bus.status_changed.emit("已交卷")
