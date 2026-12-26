"""M3 tests: AST guard, Windows sandbox, JSON extraction, solver loop."""

from __future__ import annotations

import pytest

from app.core.pta.models import Problem, ProblemType, Sample
from app.core.sandbox.ast_guard import SecurityViolationError, audit
from app.core.sandbox.win_runner import SandboxRunner
from app.core.solver.loop import SolverLoop
from app.core.solver.provider import extract_json
from app.core.solver.prompts import SYSTEM_OBJECTIVE, SYSTEM_PROGRAMMING, format_feedback, objective_payload


def test_ast_guard_blocks_dangerous_constructs() -> None:
    audit("import sys\nn = int(sys.stdin.readline())\nprint(n * 2)")
    for bad in [
        "import os\nos.system('calc')",
        "import subprocess\nsubprocess.run(['cmd'])",
        "print(''.__class__.__mro__[1].__subclasses__())",
        "eval('1+1')",
        "open('C:/secret.txt').read()",
    ]:
        with pytest.raises(SecurityViolationError):
            audit(bad)


def test_sandbox_python_ac_wa_tle_security() -> None:
    runner = SandboxRunner(timeout_sec=0.6, memory_mb=256)
    samples = [Sample(input="2 3\n", output="5"), Sample(input="10 20\n", output="30")]
    good = "a, b = map(int, input().split())\nprint(a + b)"
    results = runner.run_samples(good, samples)
    assert all(r.status == "AC" for r in results)

    bad = "print('wrong')"
    assert all(r.status == "WA" for r in runner.run_samples(bad, samples))

    tle = runner.run("while True:\n    pass")
    assert tle.status == "TLE"

    unsafe = runner.run("import os\nos.system('echo hi')")
    assert unsafe.status == "SECURITY"

    crash = runner.run("raise RuntimeError('boom')")
    assert crash.status == "RE"


def test_extract_json_variants() -> None:
    assert extract_json('{"answers": ["A"]}') == {"answers": ["A"]}
    assert extract_json('```json\n{"code": "print(1)"}\n```') == {"code": "print(1)"}
    assert extract_json('分析如下：\n{"answers": ["TRUE"]}\n以上。') == {"answers": ["TRUE"]}


@pytest.mark.parametrize(
    ("ptype", "answers", "expected"),
    [
        (ProblemType.TRUE_OR_FALSE, ["true"], {"answer": "TRUE"}),
        (ProblemType.MULTIPLE_CHOICE, ["c"], {"answer": "C"}),
        (ProblemType.MULTIPLE_CHOICE_MORE_THAN_ONE_ANSWER, ["A", "C"], {"answers": ["A", "C"]}),
        (ProblemType.FILL_IN_THE_BLANK, ["3.14", "42"], {"answers": ["3.14", "42"]}),
    ],
)
def test_objective_payload(ptype, answers, expected) -> None:
    assert objective_payload(ptype, answers) == expected


def test_format_feedback() -> None:
    problem = Problem(id="p", problem_set_id="ps", problem_type=ProblemType.PROGRAMMING,
                      samples=[Sample(input="1", output="2"), Sample(input="3", output="6")])
    runner = SandboxRunner(timeout_sec=0.6)
    results = runner.run_samples("print(int(input()))", problem.samples)
    feedback = format_feedback(problem.samples, results)
    assert feedback and "样例 1 失败" in feedback[0] and "期望" in feedback[0]


class _MockProvider:
    def __init__(self, responses: list[str]) -> None:
        self.responses = list(responses)
        self.calls: list[str] = []

    def chat(self, system: str, user: str, image_urls: list[str] | None = None) -> str:
        self.calls.append(system)
        return self.responses.pop(0)


def test_solver_loop_objective() -> None:
    problem = Problem(id="obj-1", problem_set_id="ps", problem_type=ProblemType.MULTIPLE_CHOICE,
                      content="选择正确项\nA. 1\nB. 2")
    provider = _MockProvider(['{"answers": ["B"]}'])
    result = SolverLoop(provider, SandboxRunner(), 3).solve(problem)  # type: ignore[arg-type]
    assert result.ok and result.attempts == 1
    assert result.payload == {"answer": "B"}
    assert provider.calls[0] == SYSTEM_OBJECTIVE


def test_solver_loop_programming_repair() -> None:
    problem = Problem(
        id="prog-1", problem_set_id="ps", problem_type=ProblemType.PROGRAMMING,
        content="两数之和", samples=[Sample(input="2 3\n", output="5")],
    )
    bad = '{"code": "print(0)", "language": "PYTHON3"}'
    good = '{"code": "a,b=map(int,input().split())\\nprint(a+b)", "language": "PYTHON3"}'
    provider = _MockProvider([bad, good])
    result = SolverLoop(provider, SandboxRunner(timeout_sec=0.6), 3).solve(problem)  # type: ignore[arg-type]
    assert result.ok and result.status == "AC" and result.attempts == 2
    assert "print(a+b)" in result.payload["program"]
    assert provider.calls[0] == SYSTEM_PROGRAMMING
