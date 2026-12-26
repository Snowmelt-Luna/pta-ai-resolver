"""Judge-feedback repair and manual code submission closed loop."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from app.core.pta.models import Problem, ProblemType
from app.core.pta.session import SessionKeeper
from app.core.pta.submitter import Submitter
from app.core.sandbox.ast_guard import SecurityViolationError, audit
from app.core.sandbox.win_runner import SandboxRunner
from app.core.solver.loop import SolverLoop
from app.core.solver.provider import CloudProvider
from app.infra.config import Settings
from app.infra.db import connect
from app.infra.logger import logger


@dataclass
class RepairOutcome:
    ok: bool
    status: str
    detail: str = ""
    code: str = ""
    submission_id: str = ""
    judge_status: str = ""
    score: float | None = None
    cases: list[dict] = field(default_factory=list)
    failing: list[dict] = field(default_factory=list)


def _sample_cases(samples: list, results: list) -> tuple[list[dict], list[dict]]:
    """Convert sandbox RunResults into serialisable case dicts for the judge panel."""
    cases: list[dict] = []
    failing: list[dict] = []
    for index, (sample, result) in enumerate(zip(samples, results), 1):
        entry = {
            "name": f"样例 {index}",
            "status": result.status,
            "elapsed_ms": result.elapsed_ms,
            "expected": sample.output,
            "actual": result.stdout,
            "stderr": result.stderr or result.detail,
        }
        cases.append(entry)
        if result.status != "AC":
            failing.append(entry)
    return cases, failing


class FeedbackLoop:
    def __init__(self, settings: Settings, session: SessionKeeper, submitter: Submitter) -> None:
        self.settings = settings
        self.session = session
        self.submitter = submitter

    def latest_failed_submission(self, problem_id: str) -> dict | None:
        with connect() as conn:
            row = conn.execute(
                """
                SELECT id, status, score, detail_json FROM submissions
                WHERE problem_set_problem_id=? AND status NOT IN ('ACCEPTED', 'SUBMITTED', 'SAVED')
                ORDER BY created_at DESC, rowid DESC LIMIT 1
                """,
                (problem_id,),
            ).fetchone()
        if row is None:
            return None
        return {
            "id": row["id"],
            "status": row["status"],
            "score": row["score"],
            "detail": json.loads(row["detail_json"] or "{}"),
        }

    def _submit_and_judge(self, exam_id: str, problem: Problem, code: str, language: str) -> RepairOutcome:
        outcome = self.submitter.submit_programming(
            exam_id, problem, {"program": code, "compiler": language}
        )
        if not outcome.ok:
            return RepairOutcome(False, "SUBMIT_FAILED", detail=outcome.detail, code=code)
        sid = outcome.submission_ids[0] if outcome.submission_ids else ""
        detail = self.submitter.poll_judge(exam_id, sid) if sid else {}
        cases = [
            {
                "name": f"用例 {item.get('case')}",
                "status": str(item.get("result") or ""),
                "elapsed_ms": float(item.get("time_ms") or 0),
                "expected": "",
                "actual": str(item.get("stdout") or ""),
                "stderr": str(item.get("stderr") or item.get("error") or ""),
            }
            for item in (detail.get("cases") or [])
        ]
        failing = [
            {
                "name": f"用例 {item.get('case')}",
                "status": str(item.get("result") or ""),
                "elapsed_ms": float(item.get("time_ms") or 0),
                "expected": "",
                "actual": str(item.get("stdout") or ""),
                "stderr": str(item.get("stderr") or item.get("error") or ""),
            }
            for item in (detail.get("failing") or [])
        ]
        return RepairOutcome(
            ok=detail.get("status") == "ACCEPTED",
            status=detail.get("status") or "UNKNOWN",
            detail=outcome.detail,
            code=code,
            submission_id=sid,
            judge_status=detail.get("status") or "",
            score=detail.get("score"),
            cases=cases,
            failing=failing,
        )

    def repair_and_resubmit(
        self,
        exam_id: str,
        problem: Problem,
        previous_code: str = "",
        feedback: list[str] | None = None,
        language: str = "PYTHON3",
        custom_samples: list | None = None,
    ) -> RepairOutcome:
        """Use PTA failing cases to drive another AI repair round, then resubmit."""
        if problem.problem_type != ProblemType.PROGRAMMING:
            return RepairOutcome(False, "UNSUPPORTED", detail="仅支持编程题判题回灌修复")

        if feedback is None:
            failed = self.latest_failed_submission(problem.id)
            if failed is not None:
                feedback = self.submitter.build_judge_feedback(failed["detail"])
            else:
                feedback = ["PTA 判题未通过，请检查边界条件与输出格式。"]

        provider = CloudProvider(self.settings)
        try:
            runner = SandboxRunner(
                self.settings.solver.sandbox_timeout_sec,
                self.settings.solver.sandbox_memory_mb,
            )
            loop = SolverLoop(provider, runner, self.settings.solver.max_fix_rounds)
            result = loop.repair(problem, previous_code, feedback, language, custom_samples)
            if not result.ok:
                return RepairOutcome(False, result.status, detail=result.detail, code=result.code)
            outcome = self._submit_and_judge(
                exam_id, problem, result.payload.get("program", ""),
                result.payload.get("compiler", language),
            )
            if not outcome.code:
                outcome.code = result.code
            return outcome
        finally:
            provider.close()

    def verify_and_submit_code(
        self,
        exam_id: str,
        problem: Problem,
        code: str,
        language: str = "PYTHON3",
        custom_samples: list | None = None,
    ) -> RepairOutcome:
        """Verify manually edited code locally before submitting."""
        if problem.problem_type != ProblemType.PROGRAMMING:
            return RepairOutcome(False, "UNSUPPORTED", detail="仅支持编程题手工代码提交")
        if language == "PYTHON3":
            try:
                audit(code)
            except SecurityViolationError as exc:
                return RepairOutcome(False, "SECURITY", detail=str(exc), code=code)
        runner = SandboxRunner(
            self.settings.solver.sandbox_timeout_sec,
            self.settings.solver.sandbox_memory_mb,
        )
        samples = list(problem.samples) + list(custom_samples or [])
        cases: list[dict] = []
        failing: list[dict] = []
        if samples:
            results = runner.run_samples(code, samples, language)
            cases, failing = _sample_cases(samples, results)
            if failing:
                return RepairOutcome(
                    False, failing[0]["status"],
                    detail=f"本地样例失败 {len(failing)}/{len(cases)}：{failing[0]['stderr']}",
                    code=code,
                    cases=cases,
                    failing=failing,
                )
        logger.info("手工代码通过本地校验，准备提交 %s", problem.id)
        outcome = self._submit_and_judge(exam_id, problem, code, language)
        outcome.cases = cases or outcome.cases
        outcome.failing = failing or outcome.failing
        return outcome

    def verify_code(
        self,
        problem: Problem,
        code: str,
        language: str = "PYTHON3",
        custom_samples: list | None = None,
    ) -> RepairOutcome:
        """Run local verification only (no submission) and return per-case results."""
        if language == "PYTHON3":
            try:
                audit(code)
            except SecurityViolationError as exc:
                return RepairOutcome(False, "SECURITY", detail=str(exc), code=code)
        runner = SandboxRunner(
            self.settings.solver.sandbox_timeout_sec,
            self.settings.solver.sandbox_memory_mb,
        )
        samples = list(problem.samples) + list(custom_samples or [])
        if not samples:
            return RepairOutcome(True, "UNVERIFIED", detail="无题面样例，未做本地验证", code=code)
        results = runner.run_samples(code, samples, language)
        cases, failing = _sample_cases(samples, results)
        if failing:
            return RepairOutcome(
                False, failing[0]["status"],
                detail=f"本地样例失败 {len(failing)}/{len(cases)}：{failing[0]['stderr']}",
                code=code, cases=cases, failing=failing,
            )
        return RepairOutcome(True, "AC", detail=f"全部 {len(cases)} 个样例通过", code=code,
                             cases=cases)
