"""Generate -> PTA online debug -> feedback repair, for code and objective problems.

Verification happens on PTA's own judge through ``PtaRunner.debug`` so that all
36 compilers work without local toolchains and results match the real judge.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.core.pta.compilers import DEFAULT_COMPILER, normalize
from app.core.pta.custom_samples import load_custom_samples
from app.core.pta.image_refs import extract_image_urls
from app.core.pta.models import CODE_TYPES, OBJECTIVE_TYPES, Problem, Sample
from app.core.pta.runner import DebugOutcome, PtaRunner
from app.core.solver.prompts import (
    SYSTEM_OBJECTIVE,
    format_debug_feedback,
    objective_payload,
    objective_prompt,
    programming_prompt,
    system_prompt_for,
)
from app.core.solver.provider import CloudProvider, ProviderError, extract_json
from app.infra.logger import logger


@dataclass
class SolveResult:
    problem_id: str
    ok: bool
    status: str                      # AC / SAMPLE_FAILED / COMPILE_ERROR / PROVIDER_ERROR / GENERATED ...
    payload: dict[str, Any] = field(default_factory=dict)
    code: str = ""
    compiler: str = DEFAULT_COMPILER
    attempts: int = 0
    detail: str = ""
    cases: list[dict[str, Any]] = field(default_factory=list)
    compile_log: str = ""


def _with_custom_samples(problem_id: str, extra_tests: list[tuple[str, str]] | None) -> list[tuple[str, str]]:
    merged = list(extra_tests or [])
    for sample in load_custom_samples(problem_id):
        pair = (sample.input, sample.output)
        if pair not in merged:
            merged.append(pair)
    return merged


def _case_dicts(samples: list[Sample], outcomes: list[DebugOutcome]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for index, outcome in enumerate(outcomes):
        sample = samples[index] if index < len(samples) else None
        rows.append({
            "name": f"样例 {index + 1}",
            "status": outcome.status,
            "elapsed_ms": outcome.time_sec * 1000,
            "expected": outcome.expected or (sample.output if sample else ""),
            "actual": outcome.stdout,
            "stderr": outcome.stderr or outcome.compile_log or outcome.detail,
        })
    return rows


class SolverLoop:
    def __init__(
        self,
        provider: CloudProvider,
        runner: PtaRunner,
        max_fix_rounds: int = 3,
    ) -> None:
        self.provider = provider
        self.runner = runner
        self.max_fix_rounds = max_fix_rounds

    # ------------------------------------------------------------------ entry
    def solve(
        self,
        exam_id: str,
        problem: Problem,
        compiler: str = DEFAULT_COMPILER,
        extra_tests: list[tuple[str, str]] | None = None,
    ) -> SolveResult:
        compiler = normalize(compiler) or DEFAULT_COMPILER
        if problem.compiler:
            compiler = problem.compiler
        images = extract_image_urls(problem.content)
        if problem.problem_type in OBJECTIVE_TYPES:
            return self._solve_objective(problem, images)
        return self._solve_code(exam_id, problem, compiler, images, extra_tests, "")

    def repair(
        self,
        exam_id: str,
        problem: Problem,
        previous_code: str,
        feedback: list[str],
        compiler: str = DEFAULT_COMPILER,
        extra_tests: list[tuple[str, str]] | None = None,
    ) -> SolveResult:
        """Repair existing code using judge feedback, then re-verify online."""
        compiler = normalize(compiler) or DEFAULT_COMPILER
        return self._solve_code(
            exam_id, problem, compiler, extract_image_urls(problem.content),
            extra_tests, previous_code, list(feedback),
        )

    # -------------------------------------------------------------- objective
    def _solve_objective(self, problem: Problem, images: list[str]) -> SolveResult:
        try:
            raw = self.provider.chat(SYSTEM_OBJECTIVE, objective_prompt(problem), images)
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

    # ------------------------------------------------------------------- code
    def _solve_code(
        self,
        exam_id: str,
        problem: Problem,
        compiler: str,
        images: list[str],
        extra_tests: list[tuple[str, str]] | None,
        previous_code: str = "",
        feedback: list[str] | None = None,
    ) -> SolveResult:
        if problem.problem_type not in CODE_TYPES:
            return SolveResult(problem.id, False, "UNSUPPORTED", detail="该题型暂不支持代码验证")

        extra_tests = _with_custom_samples(problem.id, extra_tests)
        samples: list[Sample] = list(problem.samples)
        for test_input, expected in (extra_tests or []):
            samples.append(Sample(input=test_input, output=expected))

        system = system_prompt_for(compiler)
        feedback = list(feedback or [])
        last_code = ""
        last_cases: list[dict[str, Any]] = []
        last_detail = ""
        last_log = ""

        for round_no in range(1, self.max_fix_rounds + 1):
            prompt = programming_prompt(problem, feedback, compiler)
            if round_no == 1 and previous_code:
                prompt += f"\n\n上一版代码（请在此基础上修复）：\n{previous_code}"
            try:
                raw = self.provider.chat(system, prompt, images)
                data = extract_json(raw)
            except ProviderError as exc:
                return SolveResult(
                    problem.id, False, "PROVIDER_ERROR", compiler=compiler,
                    attempts=round_no, detail=str(exc),
                )

            code = str(data.get("code") or "").strip()
            if not code:
                feedback = ["上一轮未返回有效代码，请只输出含 code 字段的 JSON。"]
                continue
            last_code = code

            if not samples:
                return SolveResult(
                    problem.id, True, "UNVERIFIED", code=code, compiler=compiler,
                    payload={"program": code, "compiler": compiler}, attempts=round_no,
                    detail="题面无样例，未做在线验证",
                )

            outcomes = self.runner.debug_samples(exam_id, problem, code, compiler, extra_tests)
            last_cases = _case_dicts(samples, outcomes)
            failed = [o for o in outcomes if not o.ok]

            if not failed and len(outcomes) == len(samples):
                return SolveResult(
                    problem.id, True, "AC", code=code, compiler=compiler,
                    payload={"program": code, "compiler": compiler}, attempts=round_no,
                    detail=f"全部 {len(outcomes)} 个样例在 PTA 在线调试通过",
                    cases=last_cases,
                )

            if outcomes and outcomes[0].status == "COMPILE_ERROR":
                last_log = outcomes[0].compile_log
                last_detail = f"第 {round_no} 轮：编译失败"
                feedback = [f"编译失败：\n{last_log[:800]}"]
            else:
                last_detail = f"第 {round_no} 轮：{len(failed)}/{len(outcomes)} 个样例未通过"
                feedback = format_debug_feedback(outcomes, samples)
            logger.info("题目 %s %s", problem.id, last_detail)

        return SolveResult(
            problem.id, False, "SAMPLE_FAILED" if not last_log else "COMPILE_ERROR",
            code=last_code, compiler=compiler, attempts=self.max_fix_rounds,
            detail=f"{last_detail}；{feedback[0][:200]}" if feedback else last_detail,
            cases=last_cases, compile_log=last_log,
        )

    # ------------------------------------------------------------- manual code
    def verify_code(
        self,
        exam_id: str,
        problem: Problem,
        code: str,
        compiler: str = DEFAULT_COMPILER,
        extra_tests: list[tuple[str, str]] | None = None,
    ) -> SolveResult:
        """Run the user's own code through PTA online debug without generating anything."""
        compiler = normalize(compiler) or DEFAULT_COMPILER
        extra_tests = _with_custom_samples(problem.id, extra_tests)
        samples: list[Sample] = list(problem.samples)
        for test_input, expected in (extra_tests or []):
            samples.append(Sample(input=test_input, output=expected))
        if not samples:
            return SolveResult(
                problem.id, True, "UNVERIFIED", code=code, compiler=compiler,
                payload={"program": code, "compiler": compiler}, detail="题面无样例，未做在线验证",
            )
        outcomes = self.runner.debug_samples(exam_id, problem, code, compiler, extra_tests)
        cases = _case_dicts(samples, outcomes)
        failed = [o for o in outcomes if not o.ok]
        if not failed and len(outcomes) == len(samples):
            return SolveResult(
                problem.id, True, "AC", code=code, compiler=compiler,
                payload={"program": code, "compiler": compiler},
                detail=f"全部 {len(outcomes)} 个样例在 PTA 在线调试通过", cases=cases,
            )
        first = failed[0] if failed else outcomes[0]
        return SolveResult(
            problem.id, False, first.status, code=code, compiler=compiler,
            payload={"program": code, "compiler": compiler},
            detail=first.detail or first.compile_log[:200] or "在线调试未通过",
            cases=cases, compile_log=first.compile_log,
        )
