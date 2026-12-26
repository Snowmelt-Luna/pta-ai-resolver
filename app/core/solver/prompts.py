"""Prompt templates split by PTA problem type."""

from __future__ import annotations

import json

from app.core.pta.models import Problem, ProblemType, Sample

SYSTEM_OBJECTIVE = (
    "你是严谨的 PTA 客观题解答引擎。只输出一个合法 JSON 对象，不要任何解释或 Markdown 代码块。"
    "格式：{\"answers\": [\"...\"]}。\n"
    "规则：判断题用 \"TRUE\" 或 \"FALSE\"；单选题用单个字母如 \"B\"；多选题用字母数组如 [\"A\", \"C\"]；"
    "填空题每一空对应数组中的一项。题目未明确小数位时保留原始浮点字符串，不要自行四舍五入。"
)

SYSTEM_PROGRAMMING = (
    "你是严谨的 PTA 编程题解答引擎。只输出一个合法 JSON 对象，不要任何解释或 Markdown 代码块。"
    "格式：{\"code\": \"完整源代码\", \"language\": \"PYTHON3\"}。\n"
    "要求：代码从标准输入读取、写入标准输出；仅使用 Python 标准库；禁止文件 I/O、网络、子进程和动态执行；"
    "若题面附带图片（规则图、公式图、示意图），必须仔细阅读图片中的全部规则与公式；"
    "注意时间复杂度与边界条件，输出格式必须与样例完全一致。"
)

SYSTEM_PROGRAMMING_CPP = (
    "你是严谨的 PTA C++ 编程题解答引擎。只输出一个合法 JSON 对象，不要任何解释或 Markdown 代码块。"
    "格式：{\"code\": \"完整 C++17 源代码\", \"language\": \"GXX\"}。\n"
    "要求：包含必要头文件，从 std::cin 读取、向 std::cout 输出；仅使用 C++17 标准库；"
    "禁止文件 I/O、system/popen、网络调用；"
    "若题面附带图片（规则图、公式图、示意图），必须仔细阅读图片中的全部规则与公式；"
    "注意时间复杂度与边界条件，输出格式必须与样例完全一致。"
)


def programming_system_prompt(language: str) -> str:
    return SYSTEM_PROGRAMMING_CPP if language.upper() in {"GXX", "G++", "CPP"} else SYSTEM_PROGRAMMING


def objective_prompt(problem: Problem) -> str:
    return (
        f"题型：{problem.problem_type.value}\n"
        f"题面：\n{problem.content}\n\n"
        "请给出该题型所有空的答案，以 JSON 数组 answers 返回。"
    )


def programming_prompt(problem: Problem, feedback: list[str] | None = None) -> str:
    parts = [f"题面：\n{problem.content}"]
    if problem.samples:
        sample_text = "\n\n".join(
            f"样例 {i}:\n输入:\n{s.input}\n输出:\n{s.output}"
            for i, s in enumerate(problem.samples, 1)
        )
        parts.append("题面样例：\n" + sample_text)
    if feedback:
        parts.append("上一轮本地样例测试反馈（请定向修复）：\n" + "\n".join(feedback))
    parts.append("请输出含完整代码的 JSON 对象。")
    return "\n\n".join(parts)


def format_feedback(samples: list[Sample], results: list, limit: int = 3) -> list[str]:
    """Build concise failure feedback for the next LLM round."""
    lines: list[str] = []
    for idx, (sample, result) in enumerate(zip(samples, results), 1):
        if result.status == "AC":
            continue
        lines.append(
            f"样例 {idx} 失败 [{result.status}]："
            f"输入={sample.input!r} 期望={sample.output!r} "
            f"实际={result.stdout.strip()!r} 错误={result.detail or result.stderr.strip()[:200]}"
        )
        if len(lines) >= limit:
            break
    return lines or ["代码未通过本地样例测试，请检查边界条件与输出格式。"]


def objective_payload(problem_type: ProblemType, answers: list[str]) -> dict:
    if problem_type == ProblemType.TRUE_OR_FALSE:
        return {"answer": "TRUE" if str(answers[0]).upper() in {"TRUE", "T", "1"} else "FALSE"}
    if problem_type == ProblemType.MULTIPLE_CHOICE:
        return {"answer": str(answers[0]).strip().upper()[:1]}
    if problem_type == ProblemType.MULTIPLE_CHOICE_MORE_THAN_ONE_ANSWER:
        items = answers[0] if len(answers) == 1 and isinstance(answers[0], list) else answers
        return {"answers": sorted({str(x).strip().upper() for x in items if str(x).strip()})}
    return {"answers": [str(x) for x in answers]}
