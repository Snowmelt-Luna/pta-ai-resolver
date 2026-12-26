"""Domain models mirroring PTA's real API payloads.

Field names follow the platform where it matters (``problemSetProblemId``,
``problemStatus``, ``compiler``) so the protocol layer can pass data through
without a second translation step.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class ProblemType(StrEnum):
    TRUE_OR_FALSE = "TRUE_OR_FALSE"
    MULTIPLE_CHOICE = "MULTIPLE_CHOICE"
    MULTIPLE_CHOICE_MORE_THAN_ONE_ANSWER = "MULTIPLE_CHOICE_MORE_THAN_ONE_ANSWER"
    FILL_IN_THE_BLANK = "FILL_IN_THE_BLANK"
    FILL_IN_THE_BLANK_FOR_PROGRAMMING = "FILL_IN_THE_BLANK_FOR_PROGRAMMING"
    CHOICE_BLANK = "CHOICE_BLANK"
    PROGRAMMING = "PROGRAMMING"
    CODE_COMPLETION = "CODE_COMPLETION"
    MULTIPLE_FILE = "MULTIPLE_FILE"
    SQL_PROGRAMMING = "SQL_PROGRAMMING"


# detailKey used inside POST /api/exams/{examId}/exam-submissions
DETAIL_KEYS: dict[ProblemType, str] = {
    ProblemType.TRUE_OR_FALSE: "trueOrFalseSubmissionDetail",
    ProblemType.MULTIPLE_CHOICE: "multipleChoiceSubmissionDetail",
    ProblemType.MULTIPLE_CHOICE_MORE_THAN_ONE_ANSWER: "multipleChoiceMoreThanOneAnswerSubmissionDetail",
    ProblemType.FILL_IN_THE_BLANK: "fillInTheBlankSubmissionDetail",
    ProblemType.FILL_IN_THE_BLANK_FOR_PROGRAMMING: "fillInTheBlankForProgrammingSubmissionDetail",
    ProblemType.CHOICE_BLANK: "choiceBlankSubmissionDetail",
    ProblemType.PROGRAMMING: "programmingSubmissionDetail",
    ProblemType.CODE_COMPLETION: "codeCompletionSubmissionDetail",
    ProblemType.MULTIPLE_FILE: "programmingSubmissionDetail",
    ProblemType.SQL_PROGRAMMING: "sqlProgrammingSubmissionDetail",
}

# Problem types that carry a program + compiler and can be run/submitted with code.
CODE_TYPES: frozenset[ProblemType] = frozenset({
    ProblemType.PROGRAMMING,
    ProblemType.CODE_COMPLETION,
    ProblemType.MULTIPLE_FILE,
})

OBJECTIVE_TYPES: frozenset[ProblemType] = frozenset({
    ProblemType.TRUE_OR_FALSE,
    ProblemType.MULTIPLE_CHOICE,
    ProblemType.MULTIPLE_CHOICE_MORE_THAN_ONE_ANSWER,
    ProblemType.FILL_IN_THE_BLANK,
    ProblemType.FILL_IN_THE_BLANK_FOR_PROGRAMMING,
    ProblemType.CHOICE_BLANK,
})

SUPPORTED_TYPES: frozenset[ProblemType] = OBJECTIVE_TYPES | CODE_TYPES | {ProblemType.SQL_PROGRAMMING}

# problemStatus values returned by exam-problem-status (and inside exam-problems)
PROBLEM_STATUS_TEXT: dict[str, str] = {
    "PROBLEM_ACCEPTED": "已通过",
    "PROBLEM_WRONG_ANSWER": "未通过",
    "PROBLEM_NO_ANSWER": "未作答",
    "NO_PROBLEM_STATUS": "无记录",
    "REVIEWED": "已审核",
}


class Sample(BaseModel):
    input: str = ""
    output: str = ""


class ProblemSet(BaseModel):
    id: str
    title: str = ""
    exam_id: str | None = None
    kind: str = ""              # EXERCISE / ...
    status: str = ""            # PENDING / PROCESSING / END
    time_type: str = ""
    start_at: str | None = None
    end_at: str | None = None
    organization: str = ""
    owner: str = ""
    scoring_rule: str = ""
    permission: int = 0         # 47 = self-created (cannot submit)
    compilers: list[str] = Field(default_factory=list)
    enable_custom_test: bool = True
    total_problems: int = 0
    total_score: float = 0.0
    exam_ended: bool = False
    manageable: bool = False

    @property
    def can_submit(self) -> bool:
        # ``permission`` is a visibility bitmask (47 on ordinary course sets), so it
        # must not gate submission; only an ended set is read-only here.
        return self.status != "END" and not self.exam_ended

    @property
    def is_active(self) -> bool:
        return self.status == "PROCESSING" and not self.exam_ended


class Problem(BaseModel):
    id: str                              # problemSetProblemId
    problem_set_id: str
    problem_type: ProblemType = ProblemType.PROGRAMMING
    label: str = ""                      # e.g. "7-1"
    title: str = ""
    content: str = ""
    score: float = 0.0
    difficulty: int = 0
    accept_count: int = 0
    submit_count: int = 0
    order_index: int = 0
    compiler: str = ""                   # "" means any / NO_COMPILER
    problem_status: str = ""             # PROBLEM_ACCEPTED / PROBLEM_WRONG_ANSWER / PROBLEM_NO_ANSWER
    samples: list[Sample] = Field(default_factory=list)
    time_limit_ms: int = 0
    memory_limit_kb: int = 0
    code_size_limit_kb: int = 0
    author: str = ""
    organization: str = ""
    starred: bool = False
    cached_at: str = ""

    @property
    def status_text(self) -> str:
        return PROBLEM_STATUS_TEXT.get(self.problem_status, self.problem_status or "无记录")

    @property
    def is_accepted(self) -> bool:
        return self.problem_status == "PROBLEM_ACCEPTED"

    @property
    def is_code(self) -> bool:
        return self.problem_type in CODE_TYPES


class JudgeCase(BaseModel):
    name: str = ""                       # "0" / "custom"
    result: str = ""                     # ACCEPTED / WRONG_ANSWER / ...
    score: float = 0.0
    time_sec: float = 0.0
    memory_bytes: int = 0
    exit_code: int = 0
    signal: int = 0
    stdout: str = ""
    stderr: str = ""
    error: str = ""
    exceed: str = ""
    is_public: bool = False
    shown: bool = False                  # whether PTA disclosed the output


class CompileResult(BaseModel):
    success: bool = True
    log: str = ""
    error: str = ""


class JudgeResult(BaseModel):
    submission_id: str = ""
    status: str = ""                     # ACCEPTED / WRONG_ANSWER / COMPILE_ERROR / NEUTRAL / JUDGING
    score: float | None = None
    compiler: str = ""
    time_sec: float = 0.0
    memory_bytes: int = 0
    submitted_at: str = ""
    judged_at: str = ""
    compile: CompileResult = Field(default_factory=CompileResult)
    cases: list[JudgeCase] = Field(default_factory=list)
    public_cases: dict[str, bool] = Field(default_factory=dict)
    raw: dict[str, Any] = Field(default_factory=dict)
    timed_out: bool = False

    @property
    def is_final(self) -> bool:
        return self.status not in ("", "JUDGING", "WAITING", "PENDING", "QUEUED")

    @property
    def failing(self) -> list[JudgeCase]:
        return [c for c in self.cases if c.result not in ("ACCEPTED", "NEUTRAL", "")]


class Submission(BaseModel):
    id: str
    problem_set_problem_id: str = ""
    problem_type: ProblemType = ProblemType.PROGRAMMING
    status: str = ""
    score: float | None = None
    compiler: str = ""
    time_sec: float = 0.0
    memory_bytes: int = 0
    submitted_at: str = ""
    judged_at: str = ""
    is_preview: bool = False
    source: str = "pta"                  # pta / local
