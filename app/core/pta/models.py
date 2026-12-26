"""PTA problem types, data models and submission detail key mapping."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class ProblemType(str, Enum):
    TRUE_OR_FALSE = "TRUE_OR_FALSE"
    MULTIPLE_CHOICE = "MULTIPLE_CHOICE"
    MULTIPLE_CHOICE_MORE_THAN_ONE_ANSWER = "MULTIPLE_CHOICE_MORE_THAN_ONE_ANSWER"
    FILL_IN_THE_BLANK = "FILL_IN_THE_BLANK"
    FILL_IN_THE_BLANK_FOR_PROGRAMMING = "FILL_IN_THE_BLANK_FOR_PROGRAMMING"
    CHOICE_BLANK = "CHOICE_BLANK"
    PROGRAMMING = "PROGRAMMING"
    CODE_COMPLETION = "CODE_COMPLETION"
    SQL_PROGRAMMING = "SQL_PROGRAMMING"


# Verified from PTA exam-app production frontend (PTA-mcp PLATFORM_NOTES.md)
DETAIL_KEYS: dict[ProblemType, str] = {
    ProblemType.TRUE_OR_FALSE: "trueOrFalseSubmissionDetail",
    ProblemType.MULTIPLE_CHOICE: "multipleChoiceSubmissionDetail",
    ProblemType.MULTIPLE_CHOICE_MORE_THAN_ONE_ANSWER: "multipleChoiceMoreThanOneAnswerSubmissionDetail",
    ProblemType.FILL_IN_THE_BLANK: "fillInTheBlankSubmissionDetail",
    ProblemType.FILL_IN_THE_BLANK_FOR_PROGRAMMING: "fillInTheBlankForProgrammingSubmissionDetail",
    ProblemType.CHOICE_BLANK: "choiceBlankSubmissionDetail",
    ProblemType.PROGRAMMING: "programmingSubmissionDetail",
    ProblemType.CODE_COMPLETION: "codeCompletionSubmissionDetail",
    ProblemType.SQL_PROGRAMMING: "sqlProgrammingSubmissionDetail",
}

# First release scope: objective questions + programming
SUPPORTED_TYPES: frozenset[ProblemType] = frozenset({
    ProblemType.TRUE_OR_FALSE,
    ProblemType.MULTIPLE_CHOICE,
    ProblemType.MULTIPLE_CHOICE_MORE_THAN_ONE_ANSWER,
    ProblemType.FILL_IN_THE_BLANK,
    ProblemType.PROGRAMMING,
})

OBJECTIVE_TYPES: frozenset[ProblemType] = frozenset({
    ProblemType.TRUE_OR_FALSE,
    ProblemType.MULTIPLE_CHOICE,
    ProblemType.MULTIPLE_CHOICE_MORE_THAN_ONE_ANSWER,
    ProblemType.FILL_IN_THE_BLANK,
})


class Sample(BaseModel):
    input: str
    output: str


class ProblemSet(BaseModel):
    id: str
    title: str = ""
    exam_id: str | None = None
    course: str = ""
    end_at: str | None = None


class Problem(BaseModel):
    id: str
    problem_set_id: str
    problem_type: ProblemType
    order_index: int = 0
    title: str = ""
    content: str = ""
    config: dict[str, Any] = Field(default_factory=dict)
    samples: list[Sample] = Field(default_factory=list)
    score: float = 0.0
    starred: bool = False


class Submission(BaseModel):
    id: str
    exam_id: str
    problem_set_problem_id: str | None = None
    problem_type: ProblemType
    status: str = ""
    score: float | None = None
    detail: dict[str, Any] = Field(default_factory=dict)
