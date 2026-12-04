"""Offline tests for the lifetime and encoding of a JSONL batch."""

from dataclasses import FrozenInstanceError
import json
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from pandas import DataFrame, Series, Timestamp

from viya_cron.windows_llm.artifact_store import ArtifactRef, ArtifactStore
from viya_cron.windows_llm.artifact_store.jsonl import JsonlArtifactStore


class JsonlArtifactStoreTests(TestCase):
    def setUp(self) -> None:
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.store: ArtifactStore[DataFrame] = JsonlArtifactStore(self.directory)

    def test_writes_cas_records_as_utf8_json_lines_and_cleans_up(self) -> None:
        rows = DataFrame(
            {
                "活動": ["音樂\n會", "巡演"],
                "日期": Series([Timestamp("2026-01-02T03:04:05.123456789"), None], dtype="datetime64[ns]"),
                "比例": [1.123456789012345, float("nan")],
                "row_id": ["005", "007"],
            }
        )
        rows.index = [99, 4]

        with self.store.materialize(rows) as reference:
            self.assertIsInstance(reference, ArtifactRef)
            self.assertTrue(reference.path.is_absolute())
            self.assertEqual(reference.path.suffix, ".jsonl")
            self.assertEqual(reference.row_count, 2)
            with self.assertRaises(FrozenInstanceError):
                reference.row_count = 0

            with reference.path.open(encoding="utf-8") as file:
                lines = file.readlines()
            self.assertEqual(len(lines), 2)
            self.assertIn("活動", lines[0])
            self.assertEqual(
                [json.loads(line) for line in lines],
                [
                    {"活動": "音樂\n會", "日期": "2026-01-02T03:04:05.123456789",
                     "比例": 1.123456789012345, "row_id": "005"},
                    {"活動": "巡演", "日期": None, "比例": None, "row_id": "007"},
                ],
            )
        self.assertFalse(reference.path.exists())

    def test_empty_batches_and_rows_with_no_columns(self) -> None:
        cases = ((DataFrame(columns=["event"]), b""), (DataFrame(index=[7, 1]), b"{}\n{}\n"))
        for rows, expected in cases:
            with self.subTest(shape=rows.shape):
                with self.store.materialize(rows) as reference:
                    self.assertEqual(reference.row_count, len(rows.index))
                    self.assertEqual(reference.path.read_bytes(), expected)
                self.assertFalse(reference.path.exists())

    def test_rejects_duplicate_or_non_string_column_names(self) -> None:
        for columns in (["event", "event"], ["event", 2]):
            with self.subTest(columns=columns):
                with self.assertRaisesRegex(ValueError, "unique strings"):
                    with self.store.materialize(DataFrame([[1, 2]], columns=columns)):
                        self.fail("Invalid columns produced a reference.")
                self.assertEqual(list(self.directory.iterdir()), [])

    def test_overlapping_batches_own_distinct_files(self) -> None:
        keep = self.directory / "existing.jsonl"
        keep.write_text("{}\n", encoding="utf-8")
        with self.store.materialize(DataFrame({"event": ["first"]})) as first:
            with self.store.materialize(DataFrame({"event": ["second"]})) as second:
                self.assertNotEqual(first.path, second.path)
                self.assertEqual(json.loads(first.path.read_text(encoding="utf-8")), {"event": "first"})
                self.assertEqual(json.loads(second.path.read_text(encoding="utf-8")), {"event": "second"})
            self.assertFalse(second.path.exists())
            self.assertTrue(first.path.exists())
        self.assertEqual(list(self.directory.iterdir()), [keep])

    def test_cleans_up_after_consumer_failure(self) -> None:
        failure = RuntimeError("reader failed")
        with self.assertRaises(RuntimeError) as raised:
            with self.store.materialize(DataFrame({"event": ["活動"]})) as reference:
                raise failure
        self.assertIs(raised.exception, failure)
        self.assertFalse(reference.path.exists())

    def test_partial_write_failure_never_yields_and_removes_the_file(self) -> None:
        def fail_after_writing(rows, file, **options):
            file.write('{"event":')
            raise OSError("disk full")

        with patch.object(DataFrame, "to_json", autospec=True, side_effect=fail_after_writing):
            with self.assertRaisesRegex(OSError, "disk full"):
                with self.store.materialize(DataFrame({"event": ["活動"]})):
                    self.fail("Partial writes must not produce a reference.")
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_closing_failure_never_yields_and_removes_the_file(self) -> None:
        actual_file = NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=self.directory, delete=False,
        )
        self.addCleanup(actual_file.close)
        file = Mock(wraps=actual_file, name="artifact")
        file.name = actual_file.name
        file.mode = actual_file.mode

        def fail_after_closing():
            actual_file.close()
            raise OSError("close failed")

        file.close.side_effect = fail_after_closing
        with patch("viya_cron.windows_llm.artifact_store.jsonl.NamedTemporaryFile", return_value=file):
            with self.assertRaisesRegex(OSError, "close failed"):
                with self.store.materialize(DataFrame({"event": ["活動"]})):
                    self.fail("A failed close must not produce a reference.")
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_reports_a_standalone_cleanup_failure(self) -> None:
        with patch.object(Path, "unlink", side_effect=PermissionError("file in use")):
            with self.assertRaisesRegex(PermissionError, "file in use"):
                with self.store.materialize(DataFrame()):
                    pass

    def test_preserves_consumer_failure_if_cleanup_also_fails(self) -> None:
        failure = RuntimeError("reader failed")
        with patch.object(Path, "unlink", side_effect=PermissionError("file in use")):
            with self.assertRaises(RuntimeError) as raised:
                with self.store.materialize(DataFrame()):
                    raise failure
        self.assertIs(raised.exception, failure)
        self.assertEqual(failure.__notes__, ["Could not delete the JSONL artifact: file in use"])
