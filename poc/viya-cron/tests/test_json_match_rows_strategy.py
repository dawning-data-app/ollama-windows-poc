"""Offline contract tests for the scoped JSON MatchRows entry point."""

import asyncio
import json
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import Mock, patch

from pandas import DataFrame, Series, Timestamp

from viya_cron.windows_llm.artifact_store import ArtifactRef
from viya_cron.windows_llm.match_rows_json import MatchRowsJsonEncoder
from viya_cron.windows_llm.token_capacity.strategy import JsonMatchRowsStrategy
from viya_cron.windows_llm.tokenizer.protocols import Tokenizer


class MatchRowsJsonEncoderTests(TestCase):
    def test_encodes_compact_records_in_input_order(self) -> None:
        title = "音樂\r祭\n演出\r\n場次\u0085樂章\u2028首演\u2029終場"
        rows = DataFrame(
            {
                "活動": [title, "巡演"],
                "日期": Series(
                    [Timestamp("2026-01-02T03:04:05.123456789"), None], dtype="datetime64[ns]"
                ),
                "比例": [1.123456789012345, float("nan")],
                "row_id": ["005", "007"],
            }
        )
        rows.index = [99, 4]

        text = MatchRowsJsonEncoder.encode(rows)

        self.assertEqual(
            text,
            '[{"活動":"音樂\\r祭\\n演出\\r\\n場次\\u0085樂章\\u2028首演\\u2029終場",'
            '"日期":"2026-01-02T03:04:05.123456789","比例":1.123456789012345,"row_id":"005"},'
            '{"活動":"巡演","日期":null,"比例":null,"row_id":"007"}]',
        )
        self.assertEqual(text.splitlines(), [text])
        self.assertEqual(
            json.loads(text),
            [
                {"活動": title, "日期": "2026-01-02T03:04:05.123456789",
                 "比例": 1.123456789012345, "row_id": "005"},
                {"活動": "巡演", "日期": None, "比例": None, "row_id": "007"},
            ],
        )

    def test_empty_batches_and_rows_with_no_columns(self) -> None:
        for rows, expected in (
            (DataFrame(), "[]"),
            (DataFrame(columns=["event"]), "[]"),
            (DataFrame(index=[7, 1]), "[{},{}]"),
        ):
            with self.subTest(shape=rows.shape):
                self.assertEqual(MatchRowsJsonEncoder.encode(rows), expected)

    def test_rejects_duplicate_or_non_string_columns(self) -> None:
        for columns in (["event", "event"], ["event", 2]):
            with self.subTest(columns=columns), self.assertRaisesRegex(ValueError, "unique strings"):
                MatchRowsJsonEncoder.encode(DataFrame([[1, 2]], columns=columns))


class JsonMatchRowsStrategyTests(TestCase):
    def setUp(self) -> None:
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.tokenizer = Mock(spec=Tokenizer)
        self.tokenizer.count_tokens.return_value = 8
        self.strategy = JsonMatchRowsStrategy(self.tokenizer, self.directory)
        self.rows = DataFrame({"活動": ["首場\n演出", "第二場"]})

    def test_counts_one_encoded_string_at_each_budget_boundary(self) -> None:
        for budget in (9, 8, 7):
            with self.subTest(budget=budget):
                self.tokenizer.reset_mock()
                encoded = MatchRowsJsonEncoder.encode(self.rows)
                with patch.object(MatchRowsJsonEncoder, "encode", return_value=encoded) as encode:
                    with self.strategy.prepare(self.rows, remaining_tokens=budget) as result:
                        encode.assert_called_once_with(self.rows)
                        self.tokenizer.count_tokens.assert_called_once_with(encoded)
                        counted = self.tokenizer.count_tokens.call_args.args[0]
                        self.assertIs(counted, encoded)
                        if budget >= 8:
                            self.assertIs(result, counted)
                            self.assertEqual(list(self.directory.iterdir()), [])
                        else:
                            self.assertIsInstance(result, ArtifactRef)
                            self.assertTrue(result.path.is_absolute())
                            self.assertEqual(result.path.suffix, ".json")
                            self.assertEqual(result.row_count, 2)
                            self.assertEqual(result.path.read_bytes(), counted.encode("utf-8"))
                self.assertEqual(list(self.directory.iterdir()), [])

    def test_overflow_preserves_empty_batch_and_row_count(self) -> None:
        with self.strategy.prepare(DataFrame(), remaining_tokens=0) as result:
            self.assertEqual(result.path.read_bytes(), b"[]")
            self.assertEqual(result.row_count, 0)

    def test_encoding_failure_never_counts_or_creates_a_file(self) -> None:
        rows = DataFrame([[1, 2]], columns=["event", "event"])
        with self.assertRaisesRegex(ValueError, "unique strings"):
            with self.strategy.prepare(rows, remaining_tokens=0):
                self.fail("Invalid rows produced a result.")
        self.tokenizer.count_tokens.assert_not_called()
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_tokenizer_failure_never_creates_a_file(self) -> None:
        self.tokenizer.count_tokens.side_effect = RuntimeError("counting failed")
        with self.assertRaisesRegex(RuntimeError, "counting failed"):
            with self.strategy.prepare(self.rows, remaining_tokens=0):
                self.fail("A failed token count produced a result.")
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_invalid_capacity_never_creates_a_file(self) -> None:
        with self.assertRaisesRegex(ValueError, "remaining_tokens must be nonnegative"):
            with self.strategy.prepare(self.rows, remaining_tokens=-1):
                self.fail("An invalid capacity produced a result.")
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_closes_the_writer_before_yielding(self) -> None:
        file = NamedTemporaryFile(mode="wb", dir=self.directory, delete=False)
        self.addCleanup(file.close)

        with patch("viya_cron.windows_llm.artifact_store.json.NamedTemporaryFile", return_value=file):
            with self.strategy.prepare(self.rows, remaining_tokens=0) as result:
                self.assertTrue(file.closed)
                self.assertTrue(result.path.exists())
        self.assertFalse(result.path.exists())

    def test_overlapping_scopes_have_separate_files(self) -> None:
        with self.strategy.prepare(self.rows, remaining_tokens=0) as first:
            with self.strategy.prepare(DataFrame({"活動": ["另一場"]}), remaining_tokens=0) as second:
                self.assertNotEqual(first.path, second.path)
                self.assertEqual(json.loads(second.path.read_bytes()), [{"活動": "另一場"}])
            self.assertFalse(second.path.exists())
            self.assertTrue(first.path.exists())
        self.assertFalse(first.path.exists())

    def test_consumer_failure_removes_the_file(self) -> None:
        failure = RuntimeError("reader failed")
        with self.assertRaises(RuntimeError) as raised:
            with self.strategy.prepare(self.rows, remaining_tokens=0) as result:
                raise failure
        self.assertIs(raised.exception, failure)
        self.assertFalse(result.path.exists())

    def test_partial_write_and_close_failures_never_yield_a_reference(self) -> None:
        for operation in ("write", "close", "both"):
            with self.subTest(operation=operation):
                actual_file = NamedTemporaryFile(mode="wb", dir=self.directory, delete=False)
                self.addCleanup(actual_file.close)
                file = Mock(wraps=actual_file)
                file.name = actual_file.name

                def fail_after_partial_write(data: bytes) -> None:
                    actual_file.write(data[:8])
                    raise OSError("disk full")

                def fail_after_close() -> None:
                    actual_file.close()
                    raise OSError("close failed")

                if operation in ("write", "both"):
                    file.write.side_effect = fail_after_partial_write
                if operation in ("close", "both"):
                    file.close.side_effect = fail_after_close

                expected = "close failed" if operation == "close" else "disk full"
                with patch("viya_cron.windows_llm.artifact_store.json.NamedTemporaryFile", return_value=file):
                    with self.assertRaisesRegex(OSError, expected) as raised:
                        with self.strategy.prepare(self.rows, remaining_tokens=0):
                            self.fail("An incomplete artifact produced a reference.")
                if operation == "both":
                    self.assertEqual(raised.exception.__notes__, ["Could not close the JSON artifact: close failed"])
                self.assertEqual(list(self.directory.iterdir()), [])

    def test_reports_a_standalone_cleanup_failure(self) -> None:
        with patch.object(Path, "unlink", side_effect=PermissionError("file in use")):
            with self.assertRaisesRegex(PermissionError, "file in use"):
                with self.strategy.prepare(self.rows, remaining_tokens=0):
                    pass

    def test_preserves_consumer_failure_if_cleanup_also_fails(self) -> None:
        failure = RuntimeError("reader failed")
        with patch.object(Path, "unlink", side_effect=PermissionError("file in use")):
            with self.assertRaises(RuntimeError) as raised:
                with self.strategy.prepare(self.rows, remaining_tokens=0):
                    raise failure
        self.assertIs(raised.exception, failure)
        self.assertEqual(failure.__notes__, ["Could not delete the JSON artifact: file in use"])


class JsonMatchRowsAsyncCallerTests(IsolatedAsyncioTestCase):
    async def test_reads_inside_scope_after_awaiting(self) -> None:
        directory = Path(self.enterContext(TemporaryDirectory()))
        tokenizer = Mock(spec=Tokenizer)
        tokenizer.count_tokens.return_value = 1
        strategy = JsonMatchRowsStrategy(tokenizer, directory)

        with strategy.prepare(DataFrame({"活動": ["首演"]}), remaining_tokens=0) as result:
            await asyncio.sleep(0)
            with result.path.open(encoding="utf-8") as file:
                self.assertEqual(json.load(file), [{"活動": "首演"}])
        self.assertFalse(result.path.exists())
