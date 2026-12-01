"""Offline contract tests for the Windows LLM CAS search path."""

import unittest
from unittest.mock import Mock

from pandas import DataFrame, NA, Series
from pandas.testing import assert_frame_equal

from viya_cron.integration.table.protocols import Reader
from viya_cron.windows_llm.adapter import Adapter
from viya_cron.windows_llm.searcher import Searcher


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
