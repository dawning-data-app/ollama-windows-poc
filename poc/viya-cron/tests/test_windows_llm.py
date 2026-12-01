"""Offline contract tests for the Windows LLM CAS search path."""

import unittest
from unittest.mock import Mock, call

from pandas import DataFrame, NA, Series
from pandas.testing import assert_frame_equal

from viya_cron.integration.table.protocols import Reader
from viya_cron.windows_llm.adapter import Adapter
from viya_cron.windows_llm.searcher import Searcher
from viya_cron.windows_llm.table_probe import (
    CASTableProbe,
    CASTableProbeResult,
    TableProbe,
)


class WindowsLlmTests(unittest.TestCase):
    def test_fetch_and_search_preserve_complete_matching_rows(self) -> None:
        frame = DataFrame(
            {
                "id": [101, 102, 101, 103, 104, 105],
                "event": Series(
                    ["Straße[1]", None, "Straße[1]", "STRASSE1", 123, "STRASSE[1]"],
                    dtype=object,
                ),
                "notes": Series(
                    ["STRASSE[1]", "strasse[1]", "STRASSE[1]", NA, NA, NA],
                    dtype="string",
                ),
                "ignored": ["", "", "", "STRASSE[1]", "", ""],
            }
        )
        frame.index = [9, 4, 9, 4, 6, 1]
        original = frame.copy(deep=True)
        reader = Mock(spec=Reader)
        reader.read.return_value = frame

        fetched = Adapter(reader).fetch("Events", caslib="PUBLIC")
        matches = Searcher(columns=("event", "notes")).search(fetched, "strasse[1]")

        reader.read.assert_called_once_with("Events", caslib="PUBLIC")
        self.assertIs(fetched, frame)
        assert_frame_equal(matches, original.iloc[[0, 1, 2, 5]])
        assert_frame_equal(frame, original)

    def test_fetch_propagates_reader_failure(self) -> None:
        failure = RuntimeError("CAS read failed")
        reader = Mock(spec=Reader)
        reader.read.side_effect = failure

        with self.assertRaises(RuntimeError) as raised:
            Adapter(reader).fetch("Events", caslib="PUBLIC")

        self.assertIs(raised.exception, failure)
        reader.read.assert_called_once_with("Events", caslib="PUBLIC")

    def test_search_skips_non_string_and_missing_values(self) -> None:
        frame = DataFrame({"event": Series([123, None, NA, "123"], dtype=object)})

        matches = Searcher(columns=("event",)).search(frame, "123")

        assert_frame_equal(matches, frame.iloc[[3]])

    def test_search_preserves_keyword_whitespace(self) -> None:
        frame = DataFrame({"event": ["prefix show today", "show", "showtime"]})

        matches = Searcher(columns=("event",)).search(frame, " show ")

        assert_frame_equal(matches, frame.iloc[[0]])

    def test_search_preserves_empty_result_schema(self) -> None:
        frame = DataFrame({"id": [1], "event": Series(["show"], dtype="string")})
        empty = frame.iloc[:0]
        searcher = Searcher(columns=("event",))

        assert_frame_equal(searcher.search(frame, "absent"), empty)
        assert_frame_equal(searcher.search(empty, "show"), empty)

    def test_search_rejects_invalid_columns_and_keyword(self) -> None:
        with self.assertRaises(ValueError):
            Searcher(columns=())
        with self.assertRaises(TypeError):
            Searcher(columns="event")

        frame = DataFrame({"event": ["show"]})
        with self.assertRaises(ValueError):
            Searcher(columns=("event",)).search(frame, " \t")
        with self.assertRaises(KeyError):
            Searcher(columns=("event", "missing")).search(frame, "show")


class CASTableProbeTests(unittest.TestCase):
    def test_explicitly_inherits_table_probe(self) -> None:
        self.assertIn(TableProbe, CASTableProbe.__bases__)

    def test_matches_keep_the_requested_source_and_complete_rows(self) -> None:
        first_table = DataFrame(
            {
                "id": [101, 102, 103, 104],
                "event": Series(["Straße[1]", "STRASSE1", NA, "STRASSE[1]"], dtype="string"),
                "venue": ["North", "South", "East", "West"],
            }
        )
        first_table.index = [9, 4, 2, 9]
        second_table = DataFrame({"id": [201], "event": ["strasse[1]"], "venue": ["East"]})
        second_table.index = [3]
        reader = Mock(spec=Reader)
        reader.read.side_effect = [first_table, second_table]
        searcher = Mock(spec=Searcher, wraps=Searcher(columns=("event",)))
        probe: TableProbe = CASTableProbe(Adapter(reader), searcher)

        first = probe.probe(caslib="Public", table_name="LiveEvents", keyword="strasse[1]")
        second = probe.probe(caslib="Archive", table_name="PastEvents", keyword="strasse[1]")

        self.assertEqual(
            reader.read.call_args_list,
            [call("LiveEvents", caslib="Public"), call("PastEvents", caslib="Archive")],
        )
        self.assertEqual(searcher.search.call_count, 2)
        for invocation, table in zip(searcher.search.call_args_list, (first_table, second_table)):
            self.assertIs(invocation.args[0], table)
            self.assertEqual(invocation.args[1], "strasse[1]")
        self.assertIsInstance(first, CASTableProbeResult)
        self.assertEqual((first.caslib, first.table_name), ("Public", "LiveEvents"))
        self.assertEqual((second.caslib, second.table_name), ("Archive", "PastEvents"))
        assert_frame_equal(first.matched_rows, first_table.iloc[[0, 3]])
        assert_frame_equal(second.matched_rows, second_table)

    def test_empty_results_keep_source_and_schema(self) -> None:
        table = DataFrame({"id": [1], "event": Series(["show"], dtype="string")})
        empty = table.iloc[:0]
        for table_in in (table, empty):
            with self.subTest(row_count=len(table_in)):
                reader = Mock(spec=Reader)
                reader.read.return_value = table_in
                probe = CASTableProbe(Adapter(reader), Searcher(columns=("event",)))

                result = probe.probe(caslib="Public", table_name="Events", keyword="absent")

                reader.read.assert_called_once_with("Events", caslib="Public")
                self.assertEqual((result.caslib, result.table_name), ("Public", "Events"))
                assert_frame_equal(result.matched_rows, empty)

    def test_read_failure_propagates_without_searching(self) -> None:
        failure = RuntimeError("CAS read failed")
        reader = Mock(spec=Reader)
        reader.read.side_effect = failure
        searcher = Mock(spec=Searcher)
        probe = CASTableProbe(Adapter(reader), searcher)

        with self.assertRaises(RuntimeError) as raised:
            probe.probe(caslib="Public", table_name="Events", keyword="show")

        self.assertIs(raised.exception, failure)
        reader.read.assert_called_once_with("Events", caslib="Public")
        searcher.search.assert_not_called()

    def test_search_errors_propagate(self) -> None:
        reader = Mock(spec=Reader)
        reader.read.return_value = DataFrame({"event": ["show"]})

        for columns, keyword, error in (
            (("event",), " ", ValueError),
            (("event", "missing"), "show", KeyError),
        ):
            with self.subTest(error=error):
                reader.reset_mock()
                probe = CASTableProbe(Adapter(reader), Searcher(columns=columns))

                with self.assertRaises(error):
                    probe.probe(caslib="Public", table_name="Events", keyword=keyword)

                reader.read.assert_called_once_with("Events", caslib="Public")
