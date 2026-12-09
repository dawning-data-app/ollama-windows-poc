"""Answer Q1 from one approved CAS table."""

from datetime import date

from pandas import DataFrame

from viya_cron.windows_llm.answer_pipeline import (
    AnswerReason,
    AnswerResult,
    AnswerSource,
    AnswerStatus,
    QuestionHandler,
    QuestionId,
    RentalAnswer,
)
from viya_cron.windows_llm.table_probe import (
    CASTableReadResult,
    ConfiguredTableReadProbe,
    TableProbe,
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
    def __init__(
        self, probe: TableProbe | ConfiguredTableReadProbe, *, caslib: str, table_name: str
    ) -> None:
        self._probe = probe
        self._caslib = caslib
        self._table_name = table_name

    def handle(self) -> AnswerResult:
        try:
            if isinstance(self._probe, ConfiguredTableReadProbe):
                result = self._probe.read_configured_table(
                    caslib=self._caslib, table_name=self._table_name
                )
            else:
                lookup = self._probe.probe(
                    caslib=self._caslib, table_name=self._table_name, keyword=Q1_KEYWORD
                )
                result = CASTableReadResult(lookup.caslib, lookup.table_name, lookup.matched_rows)
        except Exception:
            return q1_query_failed()
        return evaluate_q1(result.rows, source=AnswerSource(result.caslib, result.table_name))


def q1_query_failed() -> AnswerResult:
    return AnswerResult(
        QuestionId.Q1.value, AnswerStatus.INDETERMINATE, reason=AnswerReason.QUERY_FAILED
    )


def evaluate_q1(rows: DataFrame, *, source: AnswerSource) -> AnswerResult:
    question_id = QuestionId.Q1.value
    if not set(_COLUMNS).issubset(rows.columns):
        return AnswerResult(
            question_id,
            AnswerStatus.INDETERMINATE,
            source=source,
            reason=AnswerReason.INVALID_SOURCE_DATA,
        )
    candidates = rows.loc[:, list(_COLUMNS)]
    if tuple(candidates.columns) != _COLUMNS:
        return AnswerResult(
            question_id,
            AnswerStatus.INDETERMINATE,
            source=source,
            reason=AnswerReason.INVALID_SOURCE_DATA,
        )

    matches = []
    for event, rental_start, rental_end, vendor, event_type, row_id in (
        candidates.itertuples(index=False, name=None)
    ):
        if not isinstance(event, str) or event != Q1_KEYWORD:
            continue

        try:
            start = _parse_iso_date(rental_start)
            end = _parse_iso_date(rental_end)
            if start > end:
                raise ValueError("rental start is after rental end")
        except ValueError:
            return AnswerResult(
                question_id,
                AnswerStatus.INDETERMINATE,
                source=source,
                reason=AnswerReason.INVALID_SOURCE_DATA,
            )

        if start <= _MONTH_END and end >= _MONTH_START:
            matches.append((vendor, event_type, rental_start, rental_end, row_id))

    if not matches:
        return AnswerResult(question_id, AnswerStatus.NO_MATCH, source=source)
    if len(matches) > 1:
        return AnswerResult(
            question_id,
            AnswerStatus.INDETERMINATE,
            source=source,
            reason=AnswerReason.MULTIPLE_MATCHES,
        )

    vendor, event_type, rental_start, rental_end, row_id = matches[0]
    if not all(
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
        source=AnswerSource(source.caslib, source.table_name, row_id),
    )
