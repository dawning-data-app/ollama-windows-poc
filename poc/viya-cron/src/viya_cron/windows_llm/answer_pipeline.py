"""Dispatch fixed question IDs and return a structured answer result."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from viya_cron.windows_llm.table_probe import RentalRow, TableReadProbe, parse_rental_rows


class QuestionId(str, Enum):
    Q1 = "Q1"
    Q2 = "Q2"
    Q3 = "Q3"
    Q4 = "Q4"
    Q5 = "Q5"
    Q6 = "Q6"


class AnswerStatus(str, Enum):
    ANSWERED = "Answered"
    NO_MATCH = "NoMatch"
    INDETERMINATE = "Indeterminate"
    FAILED = "Failed"

    __str__ = str.__str__


class AnswerReason(str, Enum):
    QUERY_FAILED = "query_failed"
    INVALID_SOURCE_DATA = "invalid_source_data"
    MULTIPLE_MATCHES = "multiple_matches"
    INVALID_QUESTION_ID = "invalid_question_id"
    UNSUPPORTED_QUESTION_ID = "unsupported_question_id"
    INSUFFICIENT_COVERAGE = "insufficient_coverage"

    __str__ = str.__str__


@dataclass(frozen=True)
class RentalAnswer:
    vendor: str
    event_type: str
    rental_start: str
    rental_end: str


@dataclass(frozen=True)
class RentalSegment:
    vendor: str
    rental_start: str
    rental_end: str
    days: int
    row_id: str


@dataclass(frozen=True)
class SegmentedRentalAnswer:
    vendors: tuple[str, ...]
    segments: tuple[RentalSegment, ...]
    total_days: int


@dataclass(frozen=True)
class RentalCountsAnswer:
    by_type: dict[str, int]
    by_month: dict[str, int]
    total_rows: int
    peak_count: int
    peak_months: tuple[str, ...]


@dataclass(frozen=True)
class RentalRecord:
    event: str
    row_id: str


@dataclass(frozen=True)
class OverlapDay:
    date: str
    count: int
    records: tuple[RentalRecord, ...]


@dataclass(frozen=True)
class OverlapsAnswer:
    dates: tuple[OverlapDay, ...]


@dataclass(frozen=True)
class UncoveredRange:
    start: str
    end: str
    days: int


@dataclass(frozen=True)
class UncoveredAnswer:
    ranges: tuple[UncoveredRange, ...]
    total_days: int
    rental_availability: str = "unknown"


@dataclass(frozen=True)
class CoverageAnswer:
    coverage_start: str
    coverage_end: str
    has_rental_records: bool | None
    rental_availability: str = "unknown"


type Answer = (
    RentalAnswer | SegmentedRentalAnswer | RentalCountsAnswer | OverlapsAnswer
    | UncoveredAnswer | CoverageAnswer
)


@dataclass(frozen=True)
class AnswerSource:
    caslib: str | None
    table_name: str
    row_id: str | None = None


@dataclass(frozen=True)
class AnswerEvidence:
    row_ids: tuple[str, ...]


@dataclass(frozen=True)
class AnswerResult:
    question_id: str
    status: AnswerStatus
    answer: Answer | None = None
    source: AnswerSource | None = None
    reason: AnswerReason | None = None
    evidence: AnswerEvidence | None = None


class QuestionHandler(Protocol):
    def handle(self) -> AnswerResult:
        """Answer the fixed question owned by this handler."""
        ...


class TableQuestionHandler(QuestionHandler, ABC):
    """Read and validate the fixed rental source before answering a question."""

    question_id: QuestionId

    def __init__(self, probe: TableReadProbe, *, caslib: str, table_name: str) -> None:
        self._probe = probe
        self._caslib = caslib
        self._table_name = table_name

    def handle(self) -> AnswerResult:
        question_id = self.question_id.value
        try:
            result = self._probe.read_table(caslib=self._caslib, table_name=self._table_name)
        except Exception:
            return AnswerResult(
                question_id, AnswerStatus.INDETERMINATE, reason=AnswerReason.QUERY_FAILED
            )
        if result.table_name != self._table_name or (
            result.caslib is not None and result.caslib != self._caslib
        ):
            return AnswerResult(
                question_id, AnswerStatus.INDETERMINATE, reason=AnswerReason.QUERY_FAILED
            )

        source = AnswerSource(result.caslib, result.table_name)
        try:
            rows = parse_rental_rows(result.rows)
        except ValueError:
            return AnswerResult(
                question_id, AnswerStatus.INDETERMINATE, source=source,
                reason=AnswerReason.INVALID_SOURCE_DATA,
            )
        return self._answer(rows, source)

    @abstractmethod
    def _answer(self, rows: tuple[RentalRow, ...], source: AnswerSource) -> AnswerResult:
        ...


class AnswerPipeline:
    def __init__(
        self,
        q1_handler: QuestionHandler,
        *,
        q2_handler: QuestionHandler | None = None,
        q3_handler: QuestionHandler | None = None,
        q4_handler: QuestionHandler | None = None,
        q5_handler: QuestionHandler | None = None,
        q6_handler: QuestionHandler | None = None,
    ) -> None:
        self._handlers = {
            QuestionId.Q1: q1_handler,
            QuestionId.Q2: q2_handler,
            QuestionId.Q3: q3_handler,
            QuestionId.Q4: q4_handler,
            QuestionId.Q5: q5_handler,
            QuestionId.Q6: q6_handler,
        }

    def run(self, question_id: str) -> AnswerResult:
        try:
            parsed_id = QuestionId(question_id)
        except ValueError:
            return AnswerResult(
                question_id, AnswerStatus.FAILED, reason=AnswerReason.INVALID_QUESTION_ID
            )

        handler = self._handlers[parsed_id]
        if handler is not None:
            return handler.handle()
        return AnswerResult(
            question_id, AnswerStatus.FAILED, reason=AnswerReason.UNSUPPORTED_QUESTION_ID
        )
