"""Dispatch fixed question IDs and return a structured answer result."""

from dataclasses import dataclass
from enum import Enum
from typing import Literal, Protocol


class QuestionId(str, Enum):
    Q1 = "Q1"
    Q2 = "Q2"
    Q3 = "Q3"
    Q4 = "Q4"
    Q5 = "Q5"
    Q6 = "Q6"


type AnswerStatus = Literal["Answered", "NoMatch", "Indeterminate", "Failed"]
type AnswerReason = Literal[
    "query_failed",
    "invalid_source_data",
    "multiple_matches",
    "invalid_question_id",
    "unsupported_question_id",
]


@dataclass(frozen=True)
class RentalAnswer:
    vendor: str
    event_type: str
    rental_start: str
    rental_end: str


@dataclass(frozen=True)
class AnswerSource:
    caslib: str
    table_name: str
    row_id: str | None = None


@dataclass(frozen=True)
class AnswerResult:
    question_id: str
    status: AnswerStatus
    answer: RentalAnswer | None = None
    source: AnswerSource | None = None
    reason: AnswerReason | None = None


class QuestionHandler(Protocol):
    def handle(self) -> AnswerResult:
        """Answer the fixed question owned by this handler."""
        ...


class AnswerPipeline:
    def __init__(self, q1_handler: QuestionHandler) -> None:
        self._q1_handler = q1_handler

    def run(self, question_id: str) -> AnswerResult:
        try:
            parsed_id: QuestionId | None = QuestionId(question_id)
        except ValueError:
            parsed_id = None

        match parsed_id:
            case QuestionId.Q1:
                return self._q1_handler.handle()
            case QuestionId.Q2:
                ...
            case QuestionId.Q3:
                ...
            case QuestionId.Q4:
                ...
            case QuestionId.Q5:
                ...
            case QuestionId.Q6:
                ...
            case _:
                return AnswerResult(
                    question_id, "Failed", reason="invalid_question_id"
                )

        return AnswerResult(question_id, "Failed", reason="unsupported_question_id")
