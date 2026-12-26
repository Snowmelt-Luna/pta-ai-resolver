"""Prompt templates split by problem type and target compiler."""

from __future__ import annotations

from app.core.pta.compilers import get_compiler
from app.core.pta.models import Problem, ProblemType, Sample

SYSTEM_OBJECTIVE = (
    "你是严谨的 PTA 客观题解答引擎。只输出一个合法 JSON 对象，不要任何解释或 Markdown 代码块。"
    "格式：{\"answers\": [\"...\"]}。\n"
    "规则：判断题用 \"TRUE\" 或 \"FALSE\"；单选题用单个字母如 \"B\"；多选题用字母数组如 [\"A\", \"C\"]；"
    "填空题每一空对应数组中的一项。题目未明确小数位时保留原始浮点字符串，不要自行四舍五入。"
)

# Per-language constraints appended to the programming system prompt.
_LANGUAGE_RULES: dict[str, str] = {
    "C": (
        "完整可编译的 C 代码：包含 <stdio.h> 等必要头文件，main 返回 int，"
        "用 scanf/printf 读写标准输入输出；仅使用 C 标准库；不要使用 C++ 特性。"
    ),
    "C++": (
        "完整可编译的 C++17 代码：包含必要头文件，用 std::cin/std::cout 读写标准输入输出；"
        "仅使用 C++17 标准库；不要使用 bits/stdc++.h 以外的非标准扩展。"
    ),
    "Java": (
        "完整可编译的 Java 代码：public class Main 且含 public static void main(String[] args)，"
        "用 Scanner 或 BufferedReader 读取标准输入，System.out 输出；注意类名必须为 Main。"
    ),
    "Python 3": (
        "完整可运行的 Python 3 代码：从 sys.stdin 或 input() 读取标准输入，print 输出；"
        "仅使用标准库；禁止文件 I/O、网络、子进程与动态执行。"
    ),
    "Python 2": (
        "完整可运行的 Python 2 代码：使用 print 语句或函数兼容写法、raw_input() 读取输入；"
        "仅使用标准库；禁止文件 I/O、网络、子进程与动态执行。"
    ),
    "Go": (
        "完整可编译的 Go 代码：package main 且含 func main()，用 fmt.Scan/fmt.Scanf 读取输入、"
        "fmt.Println/fmt.Printf 输出；只导入标准库；不要包含 go.mod 内容。"
    ),
    "JavaScript": (
        "完整可运行的 Node.js 代码：用 fs.readFileSync(0, 'utf8') 读取全部标准输入，"
        "console.log 输出；仅使用 Node 标准模块。"
    ),
    "Rust": (
        "完整可编译的 Rust 代码：含 fn main()，用 std::io::stdin 读取输入，println!/print! 输出；"
        "仅使用标准库；注意 Rust 2018 版本。"
    ),
    "Kotlin": (
        "完整可编译的 Kotlin 代码：fun main() 入口，用 readLine()/Scanner 读取输入，println 输出。"
    ),
    "Swift": (
        "完整可编译的 Swift 代码：顶层代码即可，用 readLine() 读取输入，print 输出。"
    ),
    "Ruby": (
        "完整可运行的 Ruby 代码：用 gets/STDIN.read 读取输入，puts/print 输出。"
    ),
    "PHP": (
        "完整可运行的 PHP 代码：以 <?php 开头，用 fgets(STDIN) 或 file_get_contents('php://stdin') 读取输入，echo 输出。"
    ),
    "C#": (
        "完整可编译的 C# 代码：含 using System; 与 class Main 的 static void Main()，"
        "用 Console.ReadLine/Console.In 读取输入，Console.Write/WriteLine 输出。"
    ),
}

_DEFAULT_LANGUAGE_RULE = (
    "完整可运行的源代码：从标准输入读取数据、向标准输出打印结果；只使用该语言的标准库；"
    "禁止文件 I/O、网络访问与调用外部进程。"
)

_IMAGE_NOTE = (
    "若题面附带图片（规则图、公式图、示意图），必须仔细阅读图片中的全部规则与公式；"
)
_OUTPUT_NOTE = "注意时间复杂度与边界条件，输出格式必须与样例完全一致。"


def system_prompt_for(language: str) -> str:
    """System prompt for a target compiler code (e.g. ``GCC`` / ``GO`` / ``PYTHON3``)."""
    info = get_compiler(language)
    name = info.prompt_name
    rules = _LANGUAGE_RULES.get(name, _DEFAULT_LANGUAGE_RULE)
    return (
        f"你是严谨的 PTA {name} 编程题解答引擎。只输出一个合法 JSON 对象，不要任何解释或 Markdown 代码块。"
        f"格式：{{\"code\": \"完整源代码\", \"language\": \"{info.code}\"}}。\n"
        f"要求：{rules}{_IMAGE_NOTE}{_OUTPUT_NOTE}"
    )


def objective_prompt(problem: Problem) -> str:
    return (
        f"题型：{problem.problem_type.value}\n"
        f"题面：\n{problem.content}\n\n"
        "请给出该题型所有空的答案，以 JSON 数组 answers 返回。"
    )


def programming_prompt(
    problem: Problem,
    feedback: list[str] | None = None,
    language: str = "PYTHON3",
) -> str:
    info = get_compiler(language)
    parts = [
        f"目标语言：{info.language}（编译器 {info.code}，PTA 显示为 {info.label}）",
        f"题面：\n{problem.content}",
    ]
    if problem.samples:
        sample_text = "\n\n".join(
            f"样例 {i}:\n输入:\n{s.input}\n输出:\n{s.output}"
            for i, s in enumerate(problem.samples, 1)
        )
        parts.append("题面样例：\n" + sample_text)
    if problem.time_limit_ms or problem.memory_limit_kb:
        parts.append(
            f"限制：时间 {problem.time_limit_ms or '—'} ms，内存 {problem.memory_limit_kb or '—'} KB"
        )
    if feedback:
        parts.append("上一轮 PTA 在线调试反馈（请定向修复）：\n" + "\n".join(feedback))
    parts.append(f"请输出含完整 {info.language} 代码的 JSON 对象，language 字段填 \"{info.code}\"。")
    return "\n\n".join(parts)


def format_debug_feedback(outcomes: list, samples: list[Sample], limit: int = 3) -> list[str]:
    """Build concise feedback lines from PTA online-debug outcomes."""
    lines: list[str] = []
    for index, outcome in enumerate(outcomes, 1):
        if outcome.ok:
            continue
        sample = samples[index - 1] if index - 1 < len(samples) else None
        if outcome.status == "COMPILE_ERROR":
            lines.append(f"编译失败：{outcome.compile_log[:400]}")
            break
        lines.append(
            f"用例 {index} 失败 [{outcome.status}]："
            f"输入={sample.input if sample else ''!r} 期望={outcome.expected!r} "
            f"实际={outcome.stdout.strip()!r} 错误={outcome.stderr.strip()[:200] or outcome.detail[:200]}"
        )
        if len(lines) >= limit:
            break
    return lines or ["代码未通过 PTA 在线调试，请检查边界条件与输出格式。"]


def objective_payload(problem_type: ProblemType, answers: list[str]) -> dict:
    if problem_type == ProblemType.TRUE_OR_FALSE:
        return {"answer": "TRUE" if str(answers[0]).upper() in {"TRUE", "T", "1"} else "FALSE"}
    if problem_type == ProblemType.MULTIPLE_CHOICE:
        return {"answer": str(answers[0]).strip().upper()[:1]}
    if problem_type == ProblemType.MULTIPLE_CHOICE_MORE_THAN_ONE_ANSWER:
        items = answers[0] if len(answers) == 1 and isinstance(answers[0], list) else answers
        return {"answers": sorted({str(x).strip().upper() for x in items if str(x).strip()})}
    return {"answers": [str(x) for x in answers]}
