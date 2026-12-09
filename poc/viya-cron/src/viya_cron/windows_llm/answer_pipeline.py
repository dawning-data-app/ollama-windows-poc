"""Dispatch fixed question IDs and return a structured answer result."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, replace
from enum import Enum
from typing import Protocol, cast

from viya_cron.windows_llm.table_probe import (
    ARENA_MONTH_TABLES,
    ArenaMonthMissing,
    ArenaMonthProbe,
    RentalRow,
    TableReadProbe,
    parse_arena_month_rows,
    parse_rental_rows,
)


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
    SOURCE_MISSING = "source_missing"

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
    coverage_start: str | None
    coverage_end: str | None
    has_rental_records: bool | None
    rental_availability: str = "unknown"


@dataclass(frozen=True)
class ArenaCoverageAnswer(CoverageAnswer):
    available_months: tuple[str, ...] = ()


type Answer = (
    RentalAnswer | SegmentedRentalAnswer | RentalCountsAnswer | OverlapsAnswer
    | UncoveredAnswer | CoverageAnswer
)


@dataclass(frozen=True)
class AnswerSource:
    caslib: str
    table_name: str
    row_id: str | None = None


@dataclass(frozen=True)
class TableAnswerSource:
    """A verified table and its matching row, when identified."""

    table_name: str
    row_id: str | None = None


type AnswerTableSource = AnswerSource | TableAnswerSource


@dataclass(frozen=True)
class AnswerRowSource:
    row_id: str
    source: AnswerTableSource
    row_position: int


@dataclass(frozen=True)
class AnswerEvidence:
    row_ids: tuple[str, ...]
    row_sources: tuple[AnswerRowSource, ...] = ()


@dataclass(frozen=True)
class AnswerResult:
    question_id: str
    status: AnswerStatus
    answer: Answer | None = None
    source: AnswerTableSource | None = None
    reason: AnswerReason | None = None
    evidence: AnswerEvidence | None = None
    sources: tuple[AnswerTableSource, ...] = ()


class QuestionHandler(Protocol):
    def handle(self) -> AnswerResult:
        """Answer the fixed question owned by this handler."""
        ...


@dataclass(frozen=True)
class ArenaMonthRows:
    rows: tuple[RentalRow, ...]
    sources: tuple[AnswerTableSource, ...]
    row_sources: dict[str, AnswerRowSource]

    @classmethod
    def from_tables(
        cls, tables: list[tuple[AnswerTableSource, tuple[RentalRow, ...]]],
    ) -> "ArenaMonthRows":
        return cls(
            rows=tuple(row for _, rows in tables for row in rows),
            sources=tuple(source for source, _ in tables),
            row_sources={
                row.row_id: AnswerRowSource(row.row_id, source, position)
                for source, rows in tables
                for position, row in enumerate(rows, start=1)
            },
        )

    def with_provenance(self, result: AnswerResult) -> AnswerResult:
        evidence = result.evidence
        if evidence is not None:
            evidence = replace(
                evidence, row_sources=tuple(self.row_sources[row_id] for row_id in evidence.row_ids),
            )
        return replace(result, sources=self.sources, evidence=evidence)


class TableQuestionHandler(QuestionHandler, ABC):
    """Read and validate the requested rental sources before answering a question."""

    question_id: QuestionId
    months: tuple[str, ...]

    def __init__(
        self, probe: TableReadProbe | ArenaMonthProbe, *, caslib: str, table_name: str | None = None,
    ) -> None:
        self._caslib = caslib
        self._table_name = table_name
        self._month_probe: ArenaMonthProbe | None = None
        if table_name is None:
            if not isinstance(probe, ArenaMonthProbe):
                raise TypeError("Month-based questions require an arena month probe.")
            self._month_probe = probe
        self._probe = cast(TableReadProbe, probe)

    def handle(self) -> AnswerResult:
        if self._month_probe is not None:
            return self._handle_months(self._month_probe)
        return self._handle_table()

    def _handle_table(self) -> AnswerResult:
        question_id = self.question_id.value
        assert self._table_name is not None
        try:
            result = self._probe.read_table(caslib=self._caslib, table_name=self._table_name)
        except Exception:
            return AnswerResult(
                question_id, AnswerStatus.INDETERMINATE, reason=AnswerReason.QUERY_FAILED
            )
        if (result.caslib, result.table_name) != (self._caslib, self._table_name):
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
        return self.evaluate(rows, source)

    def _handle_months(self, probe: ArenaMonthProbe) -> AnswerResult:
        data = self._read_months(probe, self.months)
        if isinstance(data, AnswerResult):
            return data
        source = data.sources[0] if len(data.sources) == 1 else None
        return data.with_provenance(self.evaluate(data.rows, source))

    def _month_source(self, month: str) -> AnswerSource:
        return AnswerSource(self._caslib, ARENA_MONTH_TABLES[month])

    def _read_months(self, probe: ArenaMonthProbe, months: tuple[str, ...]) -> ArenaMonthRows | AnswerResult:
        tables: list[tuple[AnswerTableSource, tuple[RentalRow, ...]]] = []
        for month in months:
            source = self._month_source(month)
            try:
                result = probe.read_arena_month(month)
            except ArenaMonthMissing:
                return self._month_failure(AnswerReason.SOURCE_MISSING, source)
            except Exception:
                return self._month_failure(AnswerReason.QUERY_FAILED, source)
            if (result.caslib, result.table_name) != (source.caslib, source.table_name):
                return self._month_failure(AnswerReason.QUERY_FAILED, source)
            try:
                parsed = parse_arena_month_rows(result.rows, month)
            except ValueError:
                return self._month_failure(AnswerReason.INVALID_SOURCE_DATA, source)
            tables.append((source, parsed))
        return ArenaMonthRows.from_tables(tables)

    def _month_failure(self, reason: AnswerReason, source: AnswerSource | None = None) -> AnswerResult:
        return AnswerResult(self.question_id.value, AnswerStatus.INDETERMINATE, source=source, reason=reason)

    @classmethod
    @abstractmethod
    def evaluate(cls, rows: tuple[RentalRow, ...], source: AnswerTableSource | None) -> AnswerResult:
        ...


class AnswerPipeline:
    def __init__(
        self,
        q1_handler: QuestionHandler | None = None,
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
