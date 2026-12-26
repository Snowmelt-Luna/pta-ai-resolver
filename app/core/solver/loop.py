"""Generate -> static audit -> sandbox verify -> feedback loop."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.core.pta.image_refs import extract_image_urls
from app.core.pta.models import OBJECTIVE_TYPES, Problem, Sample
from app.core.sandbox.ast_guard import SecurityViolationError, audit
from app.core.sandbox.win_runner import SandboxRunner
from app.core.solver.provider import CloudProvider, ProviderError, extract_json
from app.core.solver.prompts import (
    SYSTEM_OBJECTIVE,
    format_feedback,
    objective_payload,
    objective_prompt,
    programming_prompt,
    programming_system_prompt,
)
from app.infra.logger import logger


@dataclass
class SolveResult:
    problem_id: str
    ok: bool
    status: str
    payload: dict[str, Any] = field(default_factory=dict)
    code: str = ""
    attempts: int = 0
    detail: str = ""
    cases: list[dict[str, Any]] = field(default_factory=list)


def _case_dicts(samples: list[Sample], results: list) -> list[dict[str, Any]]:
    """Serialise sandbox results for display in the judge panel."""
    rows: list[dict[str, Any]] = []
    for index, (sample, result) in enumerate(zip(samples, results), 1):
        rows.append({
            "name": f"样例 {index}",
            "status": result.status,
            "elapsed_ms": float(result.elapsed_ms),
            "expected": sample.output,
            "actual": result.stdout,
            "stderr": result.stderr or result.detail,
        })
    return rows


class SolverLoop:
    def __init__(self, provider: CloudProvider, runner: SandboxRunner, max_fix_rounds: int = 3) -> None:
        self.provider = provider
        self.runner = runner
        self.max_fix_rounds = max_fix_rounds

    def solve(
        self,
        problem: Problem,
        language: str = "PYTHON3",
        custom_samples: list[Sample] | None = None,
    ) -> SolveResult:
        image_urls = extract_image_urls(problem.content)
        if problem.problem_type in OBJECTIVE_TYPES:
            return self._solve_objective(problem, image_urls)
        samples = list(problem.samples) + list(custom_samples or [])
        return self._verify_loop(problem, [], "", image_urls, language.upper(), samples)

    def _solve_objective(self, problem: Problem, image_urls: list[str]) -> SolveResult:
        try:
            raw = self.provider.chat(SYSTEM_OBJECTIVE, objective_prompt(problem), image_urls)
            data = extract_json(raw)
        except ProviderError as exc:
            return SolveResult(problem.id, False, "PROVIDER_ERROR", detail=str(exc))

        answers = data.get("answers")
        if answers is None and "answer" in data:
            answers = [data["answer"]]
        if not isinstance(answers, list) or not answers:
            return SolveResult(problem.id, False, "BAD_FORMAT", detail="模型未返回 answers 数组")

        flat: list[str] = []
        for item in answers:
            if isinstance(item, list):
                flat.extend(str(x) for x in item)
            else:
                flat.append(str(item))

        try:
            payload = objective_payload(problem.problem_type, flat)
        except (IndexError, ValueError) as exc:
            return SolveResult(problem.id, False, "BAD_FORMAT", detail=str(exc))

        return SolveResult(
            problem.id, True, "GENERATED", payload=payload, attempts=1,
            detail="客观题交卷前无法自查对错，结果仅供参考",
        )

    def repair(
        self,
        problem: Problem,
        previous_code: str,
        feedback: list[str],
        language: str = "PYTHON3",
        custom_samples: list[Sample] | None = None,
    ) -> SolveResult:
        """Repair an existing solution using judge feedback and re-verify locally."""
        samples = list(problem.samples) + list(custom_samples or [])
        return self._verify_loop(
            problem, list(feedback), previous_code,
            extract_image_urls(problem.content), language.upper(), samples,
        )

    def _verify_loop(
        self,
        problem: Problem,
        feedback: list[str],
        previous_code: str = "",
        image_urls: list[str] | None = None,
        language: str = "PYTHON3",
        samples: list[Sample] | None = None,
    ) -> SolveResult:
        image_urls = image_urls or []
        samples = list(samples) if samples is not None else list(problem.samples)
        system_prompt = programming_system_prompt(language)
        last_detail = ""
        last_code = ""
        last_feedback: list[str] = []
        last_cases: list[dict[str, Any]] = []

        for round_no in range(1, self.max_fix_rounds + 1):
            prompt = programming_prompt(problem, feedback) + f"\n\n请使用 {language} 语言实现。"
            if round_no == 1 and previous_code:
                prompt = programming_prompt(
                    problem, feedback + [f"上一版代码：\n{previous_code}"]
                ) + f"\n\n请使用 {language} 语言实现。"
            try:
                raw = self.provider.chat(system_prompt, prompt, image_urls)
                data = extract_json(raw)
            except ProviderError as exc:
                return SolveResult(problem.id, False, "PROVIDER_ERROR", attempts=round_no, detail=str(exc))

            code = str(data.get("code") or "").strip()
            lang = language
            last_code = code
            if not code:
                feedback.append("上一轮未返回有效代码，请只输出含 code 字段的 JSON。")
                continue

            if lang == "PYTHON3":
                try:
                    audit(code)
                except SecurityViolationError as exc:
                    feedback.append(f"静态安全审查未通过：{exc}，请改用纯标准库算法实现。")
                    last_detail = str(exc)
                    continue

            if not samples:
                logger.info("题目 %s 无题面样例，仅完成静态审查", problem.id)
                return SolveResult(
                    problem.id, True, "UNVERIFIED", code=code, attempts=round_no,
                    payload={"program": code, "compiler": lang},
                    detail="无题面样例，未做本地验证",
                )

            results = self.runner.run_samples(code, samples, lang)
            last_cases = _case_dicts(samples, results)
            failed = [r for r in results if r.status != "AC"]
            if not failed:
                return SolveResult(
                    problem.id, True, "AC", code=code, attempts=round_no,
                    payload={"program": code, "compiler": lang},
                    detail=f"全部 {len(results)} 个样例通过",
                    cases=last_cases,
                )

            last_detail = f"第 {round_no} 轮：{len(failed)}/{len(results)} 个样例失败"
            last_feedback = format_feedback(samples, results)
            feedback = last_feedback
            logger.info("题目 %s %s", problem.id, last_detail)

        hint = f"{last_detail}；{last_feedback[0][:180]}" if last_feedback else last_detail
        return SolveResult(
            problem.id, False, "SAMPLE_FAILED", code=last_code,
            attempts=self.max_fix_rounds, detail=hint, cases=last_cases,
        )
