"""Report whether the fixed rental data covers the requested November dates."""

from viya_cron.windows_llm.answer_pipeline import (
    AnswerReason,
    AnswerResult,
    AnswerSource,
    AnswerStatus,
    CoverageAnswer,
    QuestionId,
    TableQuestionHandler,
)
from viya_cron.windows_llm.table_probe import POC_SOURCE_MONTHS, RentalRow


class Q6Handler(TableQuestionHandler):
    question_id = QuestionId.Q6

    def _answer(self, rows: tuple[RentalRow, ...], source: AnswerSource) -> AnswerResult:
        # The approved POC source covers January–October, even when a month has no rows.
        return AnswerResult(
            self.question_id.value,
            AnswerStatus.INDETERMINATE,
            answer=CoverageAnswer(POC_SOURCE_MONTHS[0], POC_SOURCE_MONTHS[-1], None),
            source=source,
            reason=AnswerReason.INSUFFICIENT_COVERAGE,
        )
