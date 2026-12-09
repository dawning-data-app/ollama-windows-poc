"""Find July date ranges without a rental record."""

from calendar import monthrange
from datetime import date
from itertools import groupby

from viya_cron.windows_llm.answer_pipeline import (
    AnswerEvidence,
    AnswerResult,
    AnswerTableSource,
    AnswerStatus,
    QuestionId,
    TableQuestionHandler,
    UncoveredAnswer,
    UncoveredRange,
)
from viya_cron.windows_llm.table_probe import RentalRow


class Q5Handler(TableQuestionHandler):
    question_id = QuestionId.Q5
    months = ("2026-07",)

    @classmethod
    def evaluate(cls, rows: tuple[RentalRow, ...], source: AnswerTableSource | None) -> AnswerResult:
        july_rows = tuple(row for row in rows if row.source_month == "2026-07")
        booked = {
            day for row in july_rows
            for day in range(row.start.day, row.end.day + 1)
        }
        gaps = []
        for has_record, group in groupby(range(1, monthrange(2026, 7)[1] + 1), booked.__contains__):
            if not has_record:
                days = list(group)
                gaps.append(UncoveredRange(
                    date(2026, 7, days[0]).isoformat(), date(2026, 7, days[-1]).isoformat(), len(days),
                ))
        return AnswerResult(
            cls.question_id.value,
            AnswerStatus.ANSWERED,
            answer=UncoveredAnswer(tuple(gaps), sum(gap.days for gap in gaps)),
            source=source,
            evidence=AnswerEvidence(tuple(sorted(row.row_id for row in july_rows))),
        )
