"""Report whether the fixed rental data covers the requested November dates."""

from dataclasses import replace
from datetime import date

from viya_cron.windows_llm.answer_pipeline import (
    AnswerEvidence,
    AnswerReason,
    AnswerResult,
    AnswerSource,
    AnswerStatus,
    ArenaCoverageAnswer,
    CoverageAnswer,
    QuestionId,
    TableQuestionHandler,
)
from viya_cron.windows_llm.table_probe import ArenaMonthProbe, POC_SOURCE_MONTHS, RentalRow


class Q6Handler(TableQuestionHandler):
    question_id = QuestionId.Q6

    months = ("2026-11",)

    def _handle_months(self, probe: ArenaMonthProbe) -> AnswerResult:
        try:
            coverage = probe.list_arena_months()
        except Exception:
            return self._month_failure(AnswerReason.QUERY_FAILED)
        start, end = (coverage[0], coverage[-1]) if coverage else (None, None)
        sources = tuple(self._month_source(month) for month in coverage)
        if self.months[0] not in coverage:
            return AnswerResult(
                self.question_id.value,
                AnswerStatus.INDETERMINATE,
                answer=ArenaCoverageAnswer(start, end, None, available_months=coverage),
                reason=AnswerReason.INSUFFICIENT_COVERAGE,
                sources=sources,
            )

        data = self._read_months(probe, self.months)
        if isinstance(data, AnswerResult):
            return data
        first_day, last_day = date(2026, 11, 14), date(2026, 11, 15)
        matches = tuple(row.row_id for row in data.rows if row.start <= last_day and row.end >= first_day)
        result = data.with_provenance(AnswerResult(
            self.question_id.value,
            AnswerStatus.ANSWERED,
            answer=ArenaCoverageAnswer(start, end, bool(matches), available_months=coverage),
            source=data.sources[0],
            evidence=AnswerEvidence(matches),
        ))
        # Q6 also cites the tables whose existence was confirmed in the coverage check.
        return replace(result, sources=sources)

    def _answer(self, rows: tuple[RentalRow, ...], source: AnswerSource | None) -> AnswerResult:
        # The approved POC source covers January–October, even when a month has no rows.
        return AnswerResult(
            self.question_id.value,
            AnswerStatus.INDETERMINATE,
            answer=CoverageAnswer(POC_SOURCE_MONTHS[0], POC_SOURCE_MONTHS[-1], None),
            source=source,
            reason=AnswerReason.INSUFFICIENT_COVERAGE,
        )
