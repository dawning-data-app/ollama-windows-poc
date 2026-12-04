"""Offline contract tests for the scoped JSON MatchRows entry point."""

import asyncio
import json
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import Mock, patch

from pandas import DataFrame, Series, Timestamp

from viya_cron.windows_llm.artifact_store import ArtifactRef, ArtifactStore
from viya_cron.windows_llm.artifact_store.json import JsonArtifactBatch, JsonArtifactStore
from viya_cron.windows_llm.match_rows_json import MatchRowsJsonEncoder
from viya_cron.windows_llm.token_capacity.policy import TokenCapacityDecision, TokenCapacityPolicy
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


class JsonArtifactStoreTests(TestCase):
    def test_materializes_prepared_json_through_explicit_artifact_store_contract(self) -> None:
        directory = Path(self.enterContext(TemporaryDirectory()))
        store: ArtifactStore[JsonArtifactBatch] = JsonArtifactStore(directory)
        batch = JsonArtifactBatch(text='[{"活動":"首演"}]', row_count=1)

        self.assertIn(ArtifactStore, JsonArtifactStore.__mro__)
        with store.materialize(batch) as reference:
            self.assertEqual(reference.path.read_bytes(), batch.text.encode("utf-8"))
            self.assertEqual(reference.row_count, batch.row_count)
        self.assertFalse(reference.path.exists())


class JsonMatchRowsStrategyTests(TestCase):
    def setUp(self) -> None:
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.strategy = JsonMatchRowsStrategy(self.directory)
        self.rows = DataFrame({"活動": ["首場\n演出", "第二場"]})
        self.text = MatchRowsJsonEncoder.encode(self.rows)
        self.row_count = len(self.rows.index)

    def test_caller_passes_one_encoded_string_and_external_decision(self) -> None:
        for budget, expected in (
            (9, TokenCapacityDecision.FITS),
            (8, TokenCapacityDecision.FITS),
            (7, TokenCapacityDecision.DOES_NOT_FIT),
        ):
            with self.subTest(budget=budget):
                tokenizer = Mock(spec=Tokenizer)
                tokenizer.count_tokens.return_value = 8
                with patch.object(
                    MatchRowsJsonEncoder, "encode", wraps=MatchRowsJsonEncoder.encode
                ) as encode:
                    text = MatchRowsJsonEncoder.encode(self.rows)
                    decision = TokenCapacityPolicy.evaluate(
                        remaining_tokens=budget, required_tokens=tokenizer.count_tokens(text)
                    )
                    self.assertIs(decision, expected)
                    with self.strategy.prepare(text, row_count=self.row_count, decision=decision) as result:
                        encode.assert_called_once_with(self.rows)
                        tokenizer.count_tokens.assert_called_once_with(text)
                        counted = tokenizer.count_tokens.call_args.args[0]
                        self.assertIs(counted, text)
                        if expected is TokenCapacityDecision.FITS:
                            self.assertIs(result, counted)
                            self.assertEqual(list(self.directory.iterdir()), [])
                        else:
                            self.assertIsInstance(result, ArtifactRef)
                            self.assertTrue(result.path.is_absolute())
                            self.assertEqual(result.path.suffix, ".json")
                            self.assertEqual(result.row_count, self.row_count)
                            self.assertEqual(result.path.read_bytes(), counted.encode("utf-8"))
                self.assertEqual(list(self.directory.iterdir()), [])

    def test_overflow_preserves_empty_batch_and_row_count(self) -> None:
        with self.strategy.prepare("[]", row_count=0, decision=TokenCapacityDecision.DOES_NOT_FIT) as result:
            self.assertEqual(result.path.read_bytes(), b"[]")
            self.assertEqual(result.row_count, 0)

    def test_invalid_decision_never_creates_a_file(self) -> None:
        with self.assertRaisesRegex(ValueError, "Expected a token capacity decision"):
            with self.strategy.prepare(self.text, row_count=self.row_count, decision="fits"):
                self.fail("An invalid decision produced a result.")
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_closes_the_writer_before_yielding(self) -> None:
        file = NamedTemporaryFile(mode="wb", dir=self.directory, delete=False)
        self.addCleanup(file.close)

        with patch("viya_cron.windows_llm.artifact_store.json.NamedTemporaryFile", return_value=file):
            with self.strategy.prepare(
                self.text, row_count=self.row_count, decision=TokenCapacityDecision.DOES_NOT_FIT
            ) as result:
                self.assertTrue(file.closed)
                self.assertTrue(result.path.exists())
        self.assertFalse(result.path.exists())

    def test_overlapping_scopes_have_separate_files(self) -> None:
        with self.strategy.prepare(
            self.text, row_count=self.row_count, decision=TokenCapacityDecision.DOES_NOT_FIT
        ) as first:
            second_text = MatchRowsJsonEncoder.encode(DataFrame({"活動": ["另一場"]}))
            with self.strategy.prepare(
                second_text, row_count=1, decision=TokenCapacityDecision.DOES_NOT_FIT
            ) as second:
                self.assertNotEqual(first.path, second.path)
                self.assertEqual(json.loads(second.path.read_bytes()), [{"活動": "另一場"}])
            self.assertFalse(second.path.exists())
            self.assertTrue(first.path.exists())
        self.assertFalse(first.path.exists())

    def test_consumer_failure_removes_the_file(self) -> None:
        failure = RuntimeError("reader failed")
        with self.assertRaises(RuntimeError) as raised:
            with self.strategy.prepare(
                self.text, row_count=self.row_count, decision=TokenCapacityDecision.DOES_NOT_FIT
            ) as result:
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
                        with self.strategy.prepare(
                            self.text, row_count=self.row_count, decision=TokenCapacityDecision.DOES_NOT_FIT
                        ):
                            self.fail("An incomplete artifact produced a reference.")
                if operation == "both":
                    self.assertEqual(raised.exception.__notes__, ["Could not close the JSON artifact: close failed"])
                self.assertEqual(list(self.directory.iterdir()), [])

    def test_reports_a_standalone_cleanup_failure(self) -> None:
        with patch.object(Path, "unlink", side_effect=PermissionError("file in use")):
            with self.assertRaisesRegex(PermissionError, "file in use"):
                with self.strategy.prepare(
                    self.text, row_count=self.row_count, decision=TokenCapacityDecision.DOES_NOT_FIT
                ):
                    pass

    def test_preserves_consumer_failure_if_cleanup_also_fails(self) -> None:
        failure = RuntimeError("reader failed")
        with patch.object(Path, "unlink", side_effect=PermissionError("file in use")):
            with self.assertRaises(RuntimeError) as raised:
                with self.strategy.prepare(
                    self.text, row_count=self.row_count, decision=TokenCapacityDecision.DOES_NOT_FIT
                ):
                    raise failure
        self.assertIs(raised.exception, failure)
        self.assertEqual(failure.__notes__, ["Could not delete the JSON artifact: file in use"])


class JsonMatchRowsAsyncCallerTests(IsolatedAsyncioTestCase):
    async def test_reads_inside_scope_after_awaiting(self) -> None:
        directory = Path(self.enterContext(TemporaryDirectory()))
        strategy = JsonMatchRowsStrategy(directory)
        rows = DataFrame({"活動": ["首演"]})
        text = MatchRowsJsonEncoder.encode(rows)

        with strategy.prepare(
            text, row_count=len(rows.index), decision=TokenCapacityDecision.DOES_NOT_FIT
        ) as result:
            await asyncio.sleep(0)
            with result.path.open(encoding="utf-8") as file:
                self.assertEqual(json.load(file), [{"活動": "首演"}])
        self.assertFalse(result.path.exists())
