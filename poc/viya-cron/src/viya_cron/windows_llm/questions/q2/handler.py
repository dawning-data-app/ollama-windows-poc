"""Report the original July–August badminton rental segments."""

from viya_cron.windows_llm.answer_pipeline import (
    AnswerEvidence,
    AnswerResult,
    AnswerTableSource,
    AnswerStatus,
    QuestionId,
    RentalSegment,
    SegmentedRentalAnswer,
    TableQuestionHandler,
)
from viya_cron.windows_llm.table_probe import RentalRow


class Q2Handler(TableQuestionHandler):
    question_id = QuestionId.Q2
    months = ("2026-07", "2026-08")

    @classmethod
    def evaluate(cls, rows: tuple[RentalRow, ...], source: AnswerTableSource | None) -> AnswerResult:
        matches = sorted(
            (
                row for row in rows
                if row.source_month in ("2026-07", "2026-08") and row.event == "2026台北羽球公開賽"
            ),
            key=lambda row: (row.start, row.end, row.row_id),
        )
        if not matches:
            return AnswerResult(cls.question_id.value, AnswerStatus.NO_MATCH, source=source)

        segments = tuple(
            RentalSegment(
                row.vendor, row.start.isoformat(), row.end.isoformat(),
                (row.end - row.start).days + 1, row.row_id,
            )
            for row in matches
        )
        return AnswerResult(
            cls.question_id.value,
            AnswerStatus.ANSWERED,
            answer=SegmentedRentalAnswer(
                tuple(sorted({segment.vendor for segment in segments})),
                segments,
                sum(segment.days for segment in segments),
            ),
            source=source,
            evidence=AnswerEvidence(tuple(sorted(segment.row_id for segment in segments))),
        )
