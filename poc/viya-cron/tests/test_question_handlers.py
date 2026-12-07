"""Verify the fixed rental questions against different table contents."""

import unittest
from unittest.mock import Mock

from pandas import DataFrame, Timestamp

from viya_cron.windows_llm.answer_pipeline import (
    AnswerEvidence, AnswerReason, AnswerResult, AnswerSource, AnswerStatus, CoverageAnswer,
    OverlapDay, OverlapsAnswer, RentalRecord, RentalSegment, SegmentedRentalAnswer,
    UncoveredAnswer, UncoveredRange,
)
from viya_cron.windows_llm.questions.q2.handler import Q2Handler
from viya_cron.windows_llm.questions.q3.handler import Q3Handler
from viya_cron.windows_llm.questions.q4.handler import Q4Handler
from viya_cron.windows_llm.questions.q5.handler import Q5Handler
from viya_cron.windows_llm.questions.q6.handler import Q6Handler
from viya_cron.windows_llm.table_probe import (
    ARENA_MONTH_TABLES, ArenaMonthProbe, CASTableReadResult, RENTAL_COLUMNS, TableReadProbe,
)


_SOURCE = AnswerSource("approved", "events")
_BADMINTON = "2026台北羽球公開賽"


def rental(row_id, month, start, end, *, event="Concert", vendor="Vendor", event_type="娛樂"):
    return {
        "event": event, "vendor": vendor, "event_type": event_type,
        "rental_start": f"2026-{month:02d}-{start:02d}",
        "rental_end": f"2026-{month:02d}-{end:02d}",
        "row_id": row_id, "source_month": f"2026-{month:02d}",
    }


class QuestionHandlerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.probe = Mock(spec=TableReadProbe)

    def _answer(self, handler, *rows):
        self.probe.reset_mock()
        self.probe.read_table.return_value = CASTableReadResult(
            _SOURCE.caslib, _SOURCE.table_name, DataFrame(rows, columns=RENTAL_COLUMNS),
        )
        result = handler(self.probe, caslib=_SOURCE.caslib, table_name=_SOURCE.table_name).handle()
        self.probe.read_table.assert_called_once_with(caslib=_SOURCE.caslib, table_name=_SOURCE.table_name)
        self.assertEqual(result.source, _SOURCE)
        return result

    def test_q2_keeps_exact_matching_segments_and_each_vendor(self) -> None:
        result = self._answer(
            Q2Handler,
            rental("august", 8, 1, 1, event=_BADMINTON, vendor="A"),
            rental("july", 7, 30, 31, event=_BADMINTON, vendor="B"),
            rental("rehearsal", 8, 2, 9, event=_BADMINTON + "彩排"),
            rental("june", 6, 6, 8, event=_BADMINTON),
        )
        self.assertEqual(result, AnswerResult(
            "Q2", AnswerStatus.ANSWERED,
            SegmentedRentalAnswer(
                ("A", "B"),
                (
                    RentalSegment("B", "2026-07-30", "2026-07-31", 2, "july"),
                    RentalSegment("A", "2026-08-01", "2026-08-01", 1, "august"),
                ),
                3,
            ),
            _SOURCE, evidence=AnswerEvidence(("august", "july")),
        ))
        self.assertEqual(
            self._answer(Q2Handler, rental("july", 7, 1, 1, event=_BADMINTON)).status,
            AnswerStatus.ANSWERED,
        )
        self.assertEqual(self._answer(Q2Handler).status, AnswerStatus.NO_MATCH)

    def test_q3_counts_original_rows_and_keeps_all_peak_months(self) -> None:
        result = self._answer(
            Q3Handler,
            rental("1", 1, 1, 1), rental("2", 1, 1, 1),
            rental("3", 8, 1, 1), rental("4", 8, 1, 1, event_type="體育"),
        )
        self.assertEqual((result.answer.total_rows, result.answer.peak_count), (4, 2))
        self.assertEqual(result.answer.by_type, {"娛樂": 3, "體育": 1})
        self.assertEqual(result.answer.by_month["2026-07"], 0)
        self.assertEqual(result.answer.peak_months, ("2026-01", "2026-08"))
        self.assertEqual(self._answer(Q3Handler).answer.peak_months, tuple(
            f"2026-{month:02d}" for month in range(1, 11)
        ))

    def test_q4_counts_same_name_as_distinct_records_and_preserves_evidence(self) -> None:
        result = self._answer(
            Q4Handler, rental("2", 8, 10, 11), rental("1", 8, 9, 10), rental("other-month", 7, 10, 11),
        )
        self.assertEqual(result.answer, OverlapsAnswer((
            OverlapDay("2026-08-10", 2, (RentalRecord("Concert", "1"), RentalRecord("Concert", "2"))),
        )))
        self.assertEqual(result.evidence, AnswerEvidence(("1", "2")))
        self.assertEqual(self._answer(Q4Handler).answer, OverlapsAnswer(()))

    def test_q5_reports_gaps_and_keeps_availability_unknown(self) -> None:
        result = self._answer(Q5Handler, rental("2", 7, 10, 30), rental("1", 7, 1, 6))
        self.assertEqual(result.answer, UncoveredAnswer((
            UncoveredRange("2026-07-07", "2026-07-09", 3),
            UncoveredRange("2026-07-31", "2026-07-31", 1),
        ), 4))
        self.assertEqual(result.evidence, AnswerEvidence(("1", "2")))
        self.assertEqual(self._answer(Q5Handler).answer, UncoveredAnswer((
            UncoveredRange("2026-07-01", "2026-07-31", 31),
        ), 31))
        self.assertEqual(self._answer(Q5Handler, rental("all", 7, 1, 31)).answer, UncoveredAnswer((), 0))

    def test_q6_reports_fixed_scope_only_after_a_valid_read(self) -> None:
        self.assertEqual(self._answer(Q6Handler), AnswerResult(
            "Q6", AnswerStatus.INDETERMINATE, CoverageAnswer("2026-01", "2026-10", None), _SOURCE,
            AnswerReason.INSUFFICIENT_COVERAGE,
        ))
        result = self._answer(Q6Handler, rental("unexpected", 11, 14, 15))
        self.assertEqual(result.reason, AnswerReason.INVALID_SOURCE_DATA)
        self.assertIsNone(result.answer)

        self.probe.read_table.side_effect = OSError("Synthetic read error")
        result = Q6Handler(self.probe, caslib=_SOURCE.caslib, table_name=_SOURCE.table_name).handle()
        self.assertEqual(result, AnswerResult(
            "Q6", AnswerStatus.INDETERMINATE, reason=AnswerReason.QUERY_FAILED,
        ))

    def test_invalid_dates_fields_and_duplicate_ids_keep_only_table_source(self) -> None:
        valid = rental("duplicate", 7, 3, 4)
        for rows in (
            (dict(valid, vendor=" "),), (dict(valid, rental_start="20260703"),),
            (dict(valid, rental_end="2026-08-01"),), (dict(valid, rental_end="2026-07-01"),),
            (valid, dict(valid, event="Other")),
        ):
            with self.subTest(rows=rows):
                self.assertEqual(self._answer(Q2Handler, *rows), AnswerResult(
                    "Q2", AnswerStatus.INDETERMINATE, source=_SOURCE, reason=AnswerReason.INVALID_SOURCE_DATA,
                ))


class ArenaMonthQuestionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.probe = Mock(spec=ArenaMonthProbe)
        self.source = AnswerSource("approved", ARENA_MONTH_TABLES["2026-08"])
        self.row = {
            "廠商": "Vendor", "租用起始日": Timestamp("2026-08-09"),
            "租用結束日": 20260810.0, "活動名稱": "Concert", "活動類型": "娛樂",
        }

    def _answer(self, *rows):
        self.probe.read_arena_month.return_value = CASTableReadResult(
            self.source.caslib, self.source.table_name, DataFrame(rows),
        )
        return Q4Handler(self.probe, caslib=self.source.caslib).handle()

    def test_identical_month_rows_keep_distinct_positions(self) -> None:
        result = self._answer(self.row, self.row)
        self.probe.read_arena_month.assert_called_once_with("2026-08")
        self.assertEqual([day.count for day in result.answer.dates], [2, 2])
        self.assertEqual(result.evidence.row_ids, ("2026-08:1", "2026-08:2"))
        self.assertEqual(
            [(item.source, item.row_position) for item in result.evidence.row_sources],
            [(self.source, 1), (self.source, 2)],
        )

    def test_month_rows_require_valid_fields_and_dates_within_the_month(self) -> None:
        for overrides in (
            {"廠商": " "}, {"租用起始日": "20260731"}, {"租用起始日": "2026-08-10T00:00:00.000000001"},
            {"租用結束日": "20260832"}, {"租用結束日": "20260808"}, {"租用結束日": None},
        ):
            with self.subTest(overrides=overrides):
                result = self._answer(self.row | overrides)
                self.assertEqual(result.reason, AnswerReason.INVALID_SOURCE_DATA)
                self.assertEqual(result.source, self.source)

    def test_month_response_identity_must_match_the_request(self) -> None:
        for caslib, table in (("other", self.source.table_name), ("approved", "wrong_table")):
            with self.subTest(caslib=caslib, table=table):
                self.probe.read_arena_month.return_value = CASTableReadResult(caslib, table, DataFrame([self.row]))
                result = Q4Handler(self.probe, caslib=self.source.caslib).handle()
                self.assertEqual(result.reason, AnswerReason.QUERY_FAILED)
                self.assertIsNone(result.answer)
