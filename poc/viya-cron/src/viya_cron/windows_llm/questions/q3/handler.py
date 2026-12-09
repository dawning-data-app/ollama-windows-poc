"""Count the raw January–October records by source month and activity type."""

from collections import Counter

from viya_cron.windows_llm.answer_pipeline import (
    AnswerEvidence,
    AnswerResult,
    AnswerTableSource,
    AnswerStatus,
    QuestionId,
    RentalCountsAnswer,
    TableQuestionHandler,
)
from viya_cron.windows_llm.table_probe import POC_SOURCE_MONTHS, RentalRow


class Q3Handler(TableQuestionHandler):
    question_id = QuestionId.Q3
    months = POC_SOURCE_MONTHS

    @classmethod
    def evaluate(cls, rows: tuple[RentalRow, ...], source: AnswerTableSource | None) -> AnswerResult:
        month_counts = Counter(row.source_month for row in rows)
        by_month = {month: month_counts[month] for month in POC_SOURCE_MONTHS}
        peak_count = max(by_month.values())
        return AnswerResult(
            cls.question_id.value,
            AnswerStatus.ANSWERED,
            answer=RentalCountsAnswer(
                dict(sorted(Counter(row.event_type for row in rows).items())),
                by_month,
                len(rows),
                peak_count,
                tuple(month for month, count in by_month.items() if count == peak_count),
            ),
            source=source,
            evidence=AnswerEvidence(tuple(sorted(row.row_id for row in rows))),
        )
