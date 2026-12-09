"""Find August dates covered by multiple rental records."""

from collections import defaultdict
from datetime import date, timedelta

from viya_cron.windows_llm.answer_pipeline import (
    AnswerEvidence,
    AnswerResult,
    AnswerTableSource,
    AnswerStatus,
    OverlapDay,
    OverlapsAnswer,
    QuestionId,
    RentalRecord,
    TableQuestionHandler,
)
from viya_cron.windows_llm.table_probe import RentalRow


class Q4Handler(TableQuestionHandler):
    question_id = QuestionId.Q4
    months = ("2026-08",)

    @classmethod
    def evaluate(cls, rows: tuple[RentalRow, ...], source: AnswerTableSource | None) -> AnswerResult:
        bookings: dict[date, list[RentalRecord]] = defaultdict(list)
        for row in rows:
            if row.source_month != "2026-08":
                continue
            record = RentalRecord(row.event, row.row_id)
            for offset in range((row.end - row.start).days + 1):
                bookings[row.start + timedelta(days=offset)].append(record)

        overlaps = tuple(
            OverlapDay(day.isoformat(), len(records), tuple(sorted(records, key=lambda record: record.row_id)))
            for day, records in sorted(bookings.items())
            if len(records) >= 2
        )
        return AnswerResult(
            cls.question_id.value,
            AnswerStatus.ANSWERED,
            answer=OverlapsAnswer(overlaps),
            source=source,
            evidence=AnswerEvidence(tuple(sorted({record.row_id for day in overlaps for record in day.records}))),
        )
