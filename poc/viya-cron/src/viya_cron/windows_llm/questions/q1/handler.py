"""Apply the Q1 answer rules to rows from an approved table."""

from dataclasses import replace
from datetime import date

from pandas import DataFrame

from viya_cron.windows_llm.answer_pipeline import (
    AnswerReason,
    AnswerResult,
    AnswerStatus,
    QuestionHandler,
    QuestionId,
    RentalAnswer,
    TableAnswerSource,
)
from viya_cron.windows_llm.table_probe import (
    ARENA_RENTAL_COLUMNS,
    arena_month_frame,
    normalize_arena_date,
)

Q1_KEYWORD = "2026Energy演唱會"
_MONTH_START = date(2026, 1, 1)
_MONTH_END = date(2026, 1, 31)
_COLUMNS = ("event", "rental_start", "rental_end", "vendor", "event_type", "row_id")


def _parse_iso_date(value: object) -> date:
    if not isinstance(value, str):
        raise ValueError("rental date must be a YYYY-MM-DD string")
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("rental date must be a YYYY-MM-DD string")
    return parsed


class Q1Handler(QuestionHandler):
    """Evaluate table rows that the caller has already read."""

    def __init__(self, rows: DataFrame, *, source: TableAnswerSource) -> None:
        self._rows = rows
        self._source = source

    def handle(self) -> AnswerResult:
        return evaluate_q1(self._rows, source=self._source)


def evaluate_q1(rows: DataFrame, *, source: TableAnswerSource) -> AnswerResult:
    question_id = QuestionId.Q1.value
    source_columns = set(rows.columns)
    arena_columns = (
        not set(_COLUMNS).issubset(source_columns)
        and rows.columns.is_unique
        and ARENA_RENTAL_COLUMNS.keys() <= source_columns
    )
    if arena_columns:
        rows = arena_month_frame(rows, _MONTH_START.isoformat()[:7])
    if not set(_COLUMNS).issubset(rows.columns):
        raise ValueError("Q1 source is missing required columns.")
    candidates = rows.loc[:, list(_COLUMNS)]
    if tuple(candidates.columns) != _COLUMNS:
        raise ValueError("Q1 source has duplicate required columns.")

    matches = []
    has_unidentified_candidate = False
    for event, rental_start, rental_end, vendor, event_type, row_id in (
        candidates.itertuples(index=False, name=None)
    ):
        unidentified = not isinstance(event, str) or not event.strip()
        if not unidentified and event != Q1_KEYWORD:
            continue

        try:
            if arena_columns:
                rental_start = normalize_arena_date(rental_start)
                rental_end = normalize_arena_date(rental_end)
            start = _parse_iso_date(rental_start)
            end = _parse_iso_date(rental_end)
            if start > end:
                raise ValueError("rental start is after rental end")
        except ValueError:
            if unidentified:
                has_unidentified_candidate = True
                continue
            return AnswerResult(
                question_id,
                AnswerStatus.INDETERMINATE,
                source=source,
                reason=AnswerReason.INVALID_SOURCE_DATA,
            )

        if start > _MONTH_END or end < _MONTH_START:
            continue
        if unidentified:
            has_unidentified_candidate = True
        else:
            matches.append((vendor, event_type, rental_start, rental_end, row_id))

    if not matches:
        if has_unidentified_candidate:
            raise ValueError("Q1 source cannot establish whether a candidate event is relevant.")
        return AnswerResult(question_id, AnswerStatus.NO_MATCH, source=source)
    if len(matches) > 1:
        return AnswerResult(
            question_id,
            AnswerStatus.INDETERMINATE,
            source=source,
            reason=AnswerReason.MULTIPLE_MATCHES,
        )

    vendor, event_type, rental_start, rental_end, row_id = matches[0]
    if has_unidentified_candidate or not all(
        isinstance(value, str) and value.strip()
        for value in (vendor, event_type, row_id)
    ):
        return AnswerResult(
            question_id,
            AnswerStatus.INDETERMINATE,
            source=source,
            reason=AnswerReason.INVALID_SOURCE_DATA,
        )
    return AnswerResult(
        question_id,
        AnswerStatus.ANSWERED,
        answer=RentalAnswer(vendor, event_type, rental_start, rental_end),
        source=replace(source, row_id=row_id),
    )
