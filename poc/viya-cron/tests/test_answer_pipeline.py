"""Offline Q1 answer and source contract through the Python entry point."""

import json
import unittest
from unittest.mock import Mock

from pandas import DataFrame, NA

from viya_cron.integration.table.protocols import Reader
from viya_cron.windows_llm.adapter import Adapter
from viya_cron.windows_llm.answer_pipeline import (
    AnswerPipeline,
    AnswerReason,
    AnswerResult,
    AnswerSource,
    AnswerStatus,
    QuestionHandler,
    RentalAnswer,
)
from viya_cron.windows_llm.questions.q1.handler import Q1Handler
from viya_cron.windows_llm.searcher import Searcher
from viya_cron.windows_llm.table_probe import CASTableProbe, CASTableProbeResult, TableProbe

_ROW = {
    "event": "2026Energy演唱會",
    "vendor": "用心音樂國際有限公司",
    "event_type": "娛樂",
    "rental_start": "2026-01-05",
    "rental_end": "2026-01-11",
    "row_id": "synthetic-301",
}
_SOURCE = AnswerSource("Synthetic", "ArenaBookings")


class AnswerPipelineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.reader = Mock(spec=Reader)
        probe = CASTableProbe(Adapter(self.reader), Searcher(columns=("event",)))
        self.pipeline = AnswerPipeline(
            Q1Handler(probe, caslib=_SOURCE.caslib, table_name=_SOURCE.table_name)
        )

    def test_result_enums_keep_existing_string_values(self) -> None:
        result = self.pipeline.run("Q2")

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

    def test_q1_explicitly_inherits_question_handler(self) -> None:
        self.assertIn(QuestionHandler, Q1Handler.__bases__)

    def test_q1_returns_the_answer_and_row_source_from_one_read(self) -> None:
        self.reader.read.return_value = DataFrame(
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
            self.pipeline.run("Q1"),
            AnswerResult(
                "Q1",
                AnswerStatus.ANSWERED,
                answer=RentalAnswer(
                    "用心音樂國際有限公司", "娛樂", "2026-01-05", "2026-01-11"
                ),
                source=AnswerSource("Synthetic", "ArenaBookings", "synthetic-301"),
            ),
        )
        self.reader.read.assert_called_once_with("ArenaBookings", caslib="Synthetic")

    def test_source_uses_the_successful_probe_result(self) -> None:
        probe = Mock(spec=TableProbe)
        probe.probe.return_value = CASTableProbeResult(
            "ReadCaslib", "ReadTable", DataFrame([_ROW])
        )
        handler = Q1Handler(probe, caslib="Approved", table_name="Bookings")

        self.assertEqual(
            AnswerPipeline(handler).run("Q1").source,
            AnswerSource("ReadCaslib", "ReadTable", "synthetic-301"),
        )
        probe.probe.assert_called_once_with(
            caslib="Approved", table_name="Bookings", keyword="2026Energy演唱會"
        )

    def test_month_boundaries_include_cross_month_rentals_without_clipping(self) -> None:
        for start, end in (("2025-12-30", "2026-01-01"), ("2026-01-31", "2026-02-02")):
            with self.subTest(start=start, end=end):
                self.reader.read.reset_mock()
                self.reader.read.return_value = DataFrame(
                    [{**_ROW, "rental_start": start, "rental_end": end}]
                )

                result = self.pipeline.run("Q1")

                self.assertEqual(result.status, AnswerStatus.ANSWERED)
                self.assertEqual(
                    result.answer, RentalAnswer("用心音樂國際有限公司", "娛樂", start, end)
                )
                self.reader.read.assert_called_once_with(
                    "ArenaBookings", caslib="Synthetic"
                )

    def test_empty_result_or_rental_outside_january_keeps_the_table_source(self) -> None:
        for rows in (
            [],
            [{**_ROW, "event": "其他活動"}],
            [{**_ROW, "rental_start": "2025-12-01", "rental_end": "2025-12-31"}],
        ):
            with self.subTest(rows=rows):
                self.reader.read.reset_mock()
                self.reader.read.return_value = DataFrame(rows, columns=tuple(_ROW))

                self.assertEqual(
                    self.pipeline.run("Q1"),
                    AnswerResult("Q1", AnswerStatus.NO_MATCH, source=_SOURCE),
                )
                self.reader.read.assert_called_once_with(
                    "ArenaBookings", caslib="Synthetic"
                )

    def test_missing_event_column_fails_within_probe_without_a_source(self) -> None:
        self.reader.read.return_value = DataFrame([_ROW]).drop(columns="event")

        self.assertEqual(
            self.pipeline.run("Q1"),
            AnswerResult(
                "Q1", AnswerStatus.INDETERMINATE, reason=AnswerReason.QUERY_FAILED
            ),
        )
        self.reader.read.assert_called_once_with("ArenaBookings", caslib="Synthetic")

    def test_missing_required_column_is_invalid_even_for_an_empty_result(self) -> None:
        table = DataFrame([_ROW]).drop(columns="vendor")
        for rows in (table, table.iloc[:0]):
            with self.subTest(row_count=len(rows)):
                self.reader.read.return_value = rows

                self.assertEqual(
                    self.pipeline.run("Q1"),
                    AnswerResult(
                        "Q1",
                        AnswerStatus.INDETERMINATE,
                        source=_SOURCE,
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
                self.reader.read.return_value = DataFrame(
                    [_ROW, {**_ROW, **changes, "row_id": "incomplete"}]
                )

                self.assertEqual(
                    self.pipeline.run("Q1"),
                    AnswerResult(
                        "Q1",
                        AnswerStatus.INDETERMINATE,
                        source=_SOURCE,
                        reason=AnswerReason.INVALID_SOURCE_DATA,
                    ),
                )

    def test_missing_answer_or_row_id_makes_the_result_indeterminate(self) -> None:
        for field, value in (("vendor", NA), ("event_type", " "), ("row_id", "")):
            with self.subTest(field=field):
                self.reader.read.return_value = DataFrame([{**_ROW, field: value}])

                self.assertEqual(
                    self.pipeline.run("Q1"),
                    AnswerResult(
                        "Q1",
                        AnswerStatus.INDETERMINATE,
                        source=_SOURCE,
                        reason=AnswerReason.INVALID_SOURCE_DATA,
                    ),
                )

    def test_multiple_matching_rows_keep_only_the_table_source(self) -> None:
        self.reader.read.return_value = DataFrame([_ROW, {**_ROW, "row_id": "another"}])

        self.assertEqual(
            self.pipeline.run("Q1"),
            AnswerResult(
                "Q1",
                AnswerStatus.INDETERMINATE,
                source=_SOURCE,
                reason=AnswerReason.MULTIPLE_MATCHES,
            ),
        )
        self.reader.read.assert_called_once_with("ArenaBookings", caslib="Synthetic")

    def test_reader_failure_returns_an_indeterminate_result_without_source(self) -> None:
        self.reader.read.side_effect = RuntimeError("CAS read failed")

        self.assertEqual(
            self.pipeline.run("Q1"),
            AnswerResult(
                "Q1", AnswerStatus.INDETERMINATE, reason=AnswerReason.QUERY_FAILED
            ),
        )
        self.reader.read.assert_called_once_with("ArenaBookings", caslib="Synthetic")

    def test_invalid_and_unimplemented_ids_preserve_the_input_without_reading(self) -> None:
        for question_id in ("q1", "Q9", "Q2", "Q3", "Q4", "Q5", "Q6"):
            with self.subTest(question_id=question_id):
                reason = (
                    AnswerReason.INVALID_QUESTION_ID
                    if question_id in ("q1", "Q9")
                    else AnswerReason.UNSUPPORTED_QUESTION_ID
                )
                self.assertEqual(
                    self.pipeline.run(question_id),
                    AnswerResult(question_id, AnswerStatus.FAILED, reason=reason),
                )
                self.reader.read.assert_not_called()
