"""Verify synchronous dispatch and the evaluation rules used by HTTP Q1."""

import json
import unittest
from unittest.mock import Mock

from pandas import DataFrame, NA

from viya_cron.windows_llm.answer_pipeline import (
    AnswerPipeline,
    AnswerReason,
    AnswerResult,
    AnswerStatus,
    QuestionHandler,
    RentalAnswer,
    TableAnswerSource,
)
from viya_cron.windows_llm.questions.q1.handler import Q1Handler


_ROW = {
    "event": "2026Energy演唱會",
    "vendor": "用心音樂國際有限公司",
    "event_type": "娛樂",
    "rental_start": "2026-01-05",
    "rental_end": "2026-01-11",
    "row_id": "synthetic-301",
}
_SOURCE = TableAnswerSource("TAIPEI_ARENA_202601_V2")


class AnswerPipelineTests(unittest.TestCase):
    def test_result_enums_keep_existing_string_values(self) -> None:
        result = AnswerPipeline().run("Q2")

        self.assertIs(result.status, AnswerStatus.FAILED)
        self.assertIs(result.reason, AnswerReason.UNSUPPORTED_QUESTION_ID)
        self.assertEqual(
            [str(status) for status in AnswerStatus],
            ["Answered", "NoMatch", "Indeterminate", "Failed"],
        )
        self.assertEqual(
            [str(reason) for reason in AnswerReason],
            [
                "query_failed",
                "invalid_source_data",
                "multiple_matches",
                "invalid_question_id",
                "unsupported_question_id",
                "insufficient_coverage",
                "source_missing",
            ],
        )
        self.assertEqual(
            json.dumps([result.status, result.reason]),
            '["Failed", "unsupported_question_id"]',
        )

    def test_sync_q1_is_unsupported_even_with_a_q2_handler(self) -> None:
        q2 = Mock(spec=QuestionHandler)
        pipeline = AnswerPipeline(q2_handler=q2)

        self.assertEqual(
            pipeline.run("Q1"),
            AnswerResult("Q1", AnswerStatus.FAILED, reason=AnswerReason.UNSUPPORTED_QUESTION_ID),
        )
        q2.handle.assert_not_called()

    def test_invalid_and_unregistered_ids_preserve_the_input_without_dispatching(self) -> None:
        q2 = Mock(spec=QuestionHandler)
        pipeline = AnswerPipeline(q2_handler=q2)
        for question_id in ("q1", "Q9", "Q3", "Q4", "Q5", "Q6"):
            with self.subTest(question_id=question_id):
                reason = (
                    AnswerReason.INVALID_QUESTION_ID
                    if question_id in ("q1", "Q9")
                    else AnswerReason.UNSUPPORTED_QUESTION_ID
                )
                self.assertEqual(
                    pipeline.run(question_id),
                    AnswerResult(question_id, AnswerStatus.FAILED, reason=reason),
                )
        q2.handle.assert_not_called()


class Q1HandlerTests(unittest.TestCase):
    def test_q1_handler_explicitly_inherits_question_handler(self) -> None:
        self.assertIn(QuestionHandler, Q1Handler.__bases__)

    def test_exact_event_and_january_rental_return_the_original_row_source(self) -> None:
        rows = DataFrame(
            [
                {**_ROW, "event": "2026Energy演唱會彩排", "row_id": "rehearsal"},
                {**_ROW, "event": "2026energy演唱會", "row_id": "different-name"},
                {
                    **_ROW,
                    "rental_start": "2026-02-01",
                    "rental_end": "2026-02-03",
                    "row_id": "february",
                },
                _ROW,
            ],
            index=[15, 20, 31, 15],
        )
        self.assertEqual(
            Q1Handler(rows, source=_SOURCE).handle(),
            AnswerResult(
                "Q1",
                AnswerStatus.ANSWERED,
                answer=RentalAnswer(
                    "用心音樂國際有限公司", "娛樂", "2026-01-05", "2026-01-11"
                ),
                source=TableAnswerSource(_SOURCE.table_name, "synthetic-301"),
            ),
        )

    def test_month_boundaries_include_cross_month_rentals_without_clipping(self) -> None:
        for start, end in (("2025-12-30", "2026-01-01"), ("2026-01-31", "2026-02-02")):
            with self.subTest(start=start, end=end):
                rows = DataFrame([{**_ROW, "rental_start": start, "rental_end": end}])
                result = Q1Handler(rows, source=_SOURCE).handle()
                self.assertEqual(result.status, AnswerStatus.ANSWERED)
                self.assertEqual(
                    result.answer, RentalAnswer("用心音樂國際有限公司", "娛樂", start, end)
                )

    def test_empty_result_or_rental_outside_january_keeps_the_table_source(self) -> None:
        for rows in (
            [],
            [{**_ROW, "event": "其他活動", "rental_start": "unused"}],
            [{**_ROW, "event": " 2026Energy演唱會"}],
            [{**_ROW, "rental_start": "2025-12-01", "rental_end": "2025-12-31"}],
            [{**_ROW, "event": None, "rental_start": "2026-02-01", "rental_end": "2026-02-02"}],
        ):
            with self.subTest(rows=rows):
                self.assertEqual(
                    Q1Handler(DataFrame(rows, columns=tuple(_ROW)), source=_SOURCE).handle(),
                    AnswerResult("Q1", AnswerStatus.NO_MATCH, source=_SOURCE),
                )

    def test_missing_required_column_is_invalid_even_for_an_empty_result(self) -> None:
        for column in ("event", "vendor"):
            table = DataFrame([_ROW]).drop(columns=column)
            for rows in (table, table.iloc[:0]):
                with self.subTest(column=column, row_count=len(rows)):
                    with self.assertRaisesRegex(ValueError, "missing required columns"):
                        Q1Handler(rows, source=_SOURCE).handle()

    def test_unidentified_candidate_requires_relevant_evidence(self) -> None:
        for changes in (
            {"event": " "},
            {"event": None, "rental_start": "unknown"},
            {"event": 42, "rental_end": "2025-12-31"},
        ):
            with self.subTest(changes=changes):
                unidentified = {**_ROW, **changes}
                with self.assertRaisesRegex(ValueError, "candidate event is relevant"):
                    Q1Handler(DataFrame([unidentified]), source=_SOURCE).handle()

                for records in ([_ROW, unidentified], [unidentified, _ROW]):
                    self.assertEqual(
                        Q1Handler(DataFrame(records), source=_SOURCE).handle(),
                        AnswerResult(
                            "Q1", AnswerStatus.INDETERMINATE, source=_SOURCE,
                            reason=AnswerReason.INVALID_SOURCE_DATA,
                        ),
                    )

    def test_invalid_same_event_dates_prevent_an_answer(self) -> None:
        for changes in (
            {"rental_start": None},
            {"rental_start": "2026-01-32"},
            {"rental_start": "20260105"},
            {"rental_end": "2026-01-04"},
        ):
            with self.subTest(changes=changes):
                rows = DataFrame([_ROW, {**_ROW, **changes, "row_id": "incomplete"}])
                self.assertEqual(
                    Q1Handler(rows, source=_SOURCE).handle(),
                    AnswerResult(
                        "Q1", AnswerStatus.INDETERMINATE, source=_SOURCE,
                        reason=AnswerReason.INVALID_SOURCE_DATA,
                    ),
                )

    def test_missing_answer_or_row_id_makes_the_result_indeterminate(self) -> None:
        for field, value in (("vendor", NA), ("event_type", " "), ("row_id", "")):
            with self.subTest(field=field, value=value):
                rows = DataFrame([{**_ROW, field: value}])
                self.assertEqual(
                    Q1Handler(rows, source=_SOURCE).handle(),
                    AnswerResult(
                        "Q1", AnswerStatus.INDETERMINATE, source=_SOURCE,
                        reason=AnswerReason.INVALID_SOURCE_DATA,
                    ),
                )

    def test_multiple_matching_rows_keep_only_the_table_source(self) -> None:
        rows = DataFrame([_ROW, {**_ROW, "row_id": "another"}])
        self.assertEqual(
            Q1Handler(rows, source=_SOURCE).handle(),
            AnswerResult(
                "Q1", AnswerStatus.INDETERMINATE, source=_SOURCE,
                reason=AnswerReason.MULTIPLE_MATCHES,
            ),
        )
