"""Tests for the solver loop: multi-language prompts, online-debug verification, repair."""

from __future__ import annotations

from app.core.pta.models import Problem, ProblemType, Sample
from app.core.pta.runner import DebugOutcome
from app.core.solver.loop import SolverLoop
from app.core.solver.prompts import (
    SYSTEM_OBJECTIVE,
    format_debug_feedback,
    objective_payload,
    system_prompt_for,
)


class _MockProvider:
    def __init__(self, responses: list[str]) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[str, str]] = []

    def chat(self, system: str, user: str, image_urls=None) -> str:
        self.calls.append((system, user))
        return self.responses.pop(0)


class _MockRunner:
    """Stands in for PtaRunner; scripts per-round debug outcomes."""

    def __init__(self, rounds: list[list[DebugOutcome]]) -> None:
        self.rounds = list(rounds)
        self.calls = 0

    def debug_samples(self, exam_id, problem, code, compiler="PYTHON3", extra_tests=None):
        self.calls += 1
        return self.rounds.pop(0) if self.rounds else []


def _problem(ptype=ProblemType.PROGRAMMING, **kw) -> Problem:
    return Problem(
        id="p-1", problem_set_id="ps-1", problem_type=ptype, title="测试题",
        content="两数之和", samples=[Sample(input="2 3\n", output="5")], **kw,
    )


def test_prompts_cover_multiple_languages() -> None:
    c_prompt = system_prompt_for("GCC")
    assert "C (gcc)" in c_prompt or "C" in c_prompt
    assert "stdio.h" in c_prompt and "GCC" in c_prompt
    go_prompt = system_prompt_for("GO")
    assert "Go" in go_prompt and "package main" in go_prompt and "GO" in go_prompt
    java_prompt = system_prompt_for("JAVAC")
    assert "class Main" in java_prompt and "JAVAC" in java_prompt
    py_prompt = system_prompt_for("PYTHON3")
    assert "Python 3" in py_prompt and "PYTHON3" in py_prompt
    assert "stdin" in system_prompt_for("RUST")


def test_loop_solves_code_in_one_round() -> None:
    provider = _MockProvider(['{"code": "a,b=map(int,input().split())\\nprint(a+b)", "language": "PYTHON3"}'])
    runner = _MockRunner([[DebugOutcome(ok=True, status="AC", stdout="5\n", expected="5")]])
    result = SolverLoop(provider, runner, 3).solve("ex-1", _problem(), "PYTHON3")  # type: ignore[arg-type]
    assert result.ok and result.status == "AC" and result.attempts == 1
    assert result.compiler == "PYTHON3"
    assert result.payload == {"program": "a,b=map(int,input().split())\nprint(a+b)", "compiler": "PYTHON3"}
    assert len(result.cases) == 1 and result.cases[0]["status"] == "AC"
    system, user = provider.calls[0]
    assert "Python 3" in system
    assert "目标语言" in user and "PYTHON3" in user


def test_loop_uses_problem_compiler_when_set() -> None:
    problem = _problem(compiler="GCC")
    provider = _MockProvider(['{"code": "int main(){}", "language": "GCC"}'])
    runner = _MockRunner([[DebugOutcome(ok=True, status="AC", stdout="5", expected="5")]])
    result = SolverLoop(provider, runner, 3).solve("ex-1", problem, "PYTHON3")  # type: ignore[arg-type]
    assert result.compiler == "GCC"
    assert "GCC" in provider.calls[0][0]


def test_loop_repairs_after_wrong_sample() -> None:
    provider = _MockProvider([
        '{"code": "print(0)", "language": "PYTHON3"}',
        '{"code": "print(5)", "language": "PYTHON3"}',
    ])
    runner = _MockRunner([
        [DebugOutcome(ok=False, status="WA", stdout="0\n", expected="5", detail="期望输出 '5'")],
        [DebugOutcome(ok=True, status="AC", stdout="5\n", expected="5")],
    ])
    result = SolverLoop(provider, runner, 3).solve("ex-1", _problem(), "PYTHON3")  # type: ignore[arg-type]
    assert result.ok and result.attempts == 2
    assert "print(5)" in result.code
    assert "上一轮 PTA 在线调试反馈" in provider.calls[1][1]


def test_loop_stops_after_compile_error_feedback() -> None:
    provider = _MockProvider(['{"code": "bad", "language": "GCC"}', '{"code": "still bad", "language": "GCC"}'])
    runner = _MockRunner([
        [DebugOutcome(ok=False, status="COMPILE_ERROR", compile_log="a.c:1: error: expected ';'")],
        [DebugOutcome(ok=False, status="COMPILE_ERROR", compile_log="a.c:2: error")],
    ])
    result = SolverLoop(provider, runner, 2).solve("ex-1", _problem(), "GCC")  # type: ignore[arg-type]
    assert not result.ok and result.status == "COMPILE_ERROR"
    assert "error" in result.compile_log
    assert "编译失败" in provider.calls[1][1]


def test_loop_returns_unverified_without_samples() -> None:
    problem = Problem(id="p-1", problem_set_id="ps-1", problem_type=ProblemType.PROGRAMMING, content="c")
    provider = _MockProvider(['{"code": "print(1)", "language": "PYTHON3"}'])
    runner = _MockRunner([])
    result = SolverLoop(provider, runner, 3).solve("ex-1", problem, "PYTHON3")  # type: ignore[arg-type]
    assert result.ok and result.status == "UNVERIFIED" and runner.calls == 0


def test_loop_objective_path() -> None:
    problem = _problem(ProblemType.MULTIPLE_CHOICE)
    provider = _MockProvider(['{"answers": ["B"]}'])
    runner = _MockRunner([])
    result = SolverLoop(provider, runner, 3).solve("ex-1", problem)  # type: ignore[arg-type]
    assert result.ok and result.payload == {"answer": "B"}
    assert provider.calls[0][0] == SYSTEM_OBJECTIVE


def test_verify_code_and_repair_use_online_debug() -> None:
    runner = _MockRunner([
        [DebugOutcome(ok=False, status="WA", stdout="wrong\n", expected="5", detail="不匹配")],
        [DebugOutcome(ok=True, status="AC", stdout="5\n", expected="5")],
    ])
    provider = _MockProvider([])
    loop = SolverLoop(provider, runner, 3)  # type: ignore[arg-type]
    bad = loop.verify_code("ex-1", _problem(), "print('wrong')", "PYTHON3")
    assert not bad.ok and bad.status == "WA"
    good = loop.verify_code("ex-1", _problem(), "print(5)", "PYTHON3")
    assert good.ok and good.status == "AC"


def test_format_debug_feedback_lines() -> None:
    samples = [Sample(input="2 3", output="5")]
    outcomes = [DebugOutcome(ok=False, status="WA", stdout="0", expected="5", detail="期望输出 '5'")]
    lines = format_debug_feedback(outcomes, samples)
    assert lines and "用例 1 失败 [WA]" in lines[0] and "期望='5'" in lines[0]

    compile_lines = format_debug_feedback([DebugOutcome(ok=False, status="COMPILE_ERROR", compile_log="boom")], samples)
    assert compile_lines[0].startswith("编译失败")


def test_objective_payload_mapping() -> None:
    assert objective_payload(ProblemType.TRUE_OR_FALSE, ["true"]) == {"answer": "TRUE"}
    assert objective_payload(ProblemType.MULTIPLE_CHOICE, ["c"]) == {"answer": "C"}
    assert objective_payload(ProblemType.MULTIPLE_CHOICE_MORE_THAN_ONE_ANSWER, ["C", "A"]) == {"answers": ["A", "C"]}
    assert objective_payload(ProblemType.FILL_IN_THE_BLANK, ["3.14", "42"]) == {"answers": ["3.14", "42"]}
