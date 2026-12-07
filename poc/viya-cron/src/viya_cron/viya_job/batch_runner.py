"""Run the six Viya questions and deliver the valid results as one batch."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, Protocol

from .question_prompts import QUESTION_PROMPTS
from .windows_llm_client import AnswerState, WindowsLLMClient, WindowsLLMClientError


@dataclass(frozen=True)
class QuestionAnswer:
    question_id: str
    conclusion: str
    answer_state: str


@dataclass(frozen=True)
class QuestionFailure:
    question_id: str
    error_message: str
    status_code: int | None


@dataclass(frozen=True)
class ResultRow:
    question_id: str
    conclusion: str
    answer_state: str
    written_at: datetime


@dataclass(frozen=True)
class BatchSummary:
    questions: tuple[QuestionAnswer | QuestionFailure, ...]
    delivery_status: Literal["accepted", "failed", "skipped"]


class BatchWriteError(Exception):
    """The writer could not confirm acceptance of the batch."""


class BatchWriter(Protocol):
    def write_batch(self, rows: tuple[ResultRow, ...]) -> None:
        """Confirm acceptance on return, or raise BatchWriteError."""
        ...


class AnswerStateMapper:
    _labels = {
        AnswerState.ANSWERED: "已作答",
        AnswerState.NO_MATCH: "查無符合條件的資料",
        AnswerState.INDETERMINATE: "無法判定",
        AnswerState.FAILED: "作答失敗",
    }

    @staticmethod
    def map(answer_state: AnswerState) -> str:
        return AnswerStateMapper._labels[answer_state]


class QuestionRunner:
    def __init__(self, client: WindowsLLMClient) -> None:
        self._client = client

    def run(self, question_id: str) -> QuestionAnswer | QuestionFailure:
        try:
            answer = self._client.answer(question_id)
        except WindowsLLMClientError as error:
            return QuestionFailure(question_id, str(error), error.status_code)

        return QuestionAnswer(
            answer.question_id,
            answer.conclusion,
            AnswerStateMapper.map(answer.answer_state),
        )


class BatchRunner:
    def __init__(self, question_runner: QuestionRunner, writer: BatchWriter) -> None:
        self._question_runner = question_runner
        self._writer = writer

    def run(self) -> BatchSummary:
        questions = tuple(
            self._question_runner.run(prompt.question_id) for prompt in QUESTION_PROMPTS
        )
        answers = [question for question in questions if isinstance(question, QuestionAnswer)]
        if not answers:
            return BatchSummary(questions, "skipped")

        written_at = datetime.now(UTC)
        rows = tuple(
            ResultRow(answer.question_id, answer.conclusion, answer.answer_state, written_at)
            for answer in answers
        )
        try:
            self._writer.write_batch(rows)
        except BatchWriteError:
            return BatchSummary(questions, "failed")
        return BatchSummary(questions, "accepted")


def run_batch(client: WindowsLLMClient, writer: BatchWriter) -> BatchSummary:
    """Process Q1–Q6 once using a caller-owned client and writer."""
    return BatchRunner(QuestionRunner(client), writer).run()
