"""Offline tests for capacity-based delivery and scoped reading."""

import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import Mock

from pandas import DataFrame

from viya_cron.windows_llm.artifact_store import ArtifactRef, ArtifactStore
from viya_cron.windows_llm.artifact_store.jsonl import JsonlArtifactStore
from viya_cron.windows_llm.token_capacity.policy import TokenCapacityDecision
from viya_cron.windows_llm.token_capacity.strategy import MatchRowsStrategy


class MatchRowsStrategyTests(TestCase):
    def test_fits_returns_original_rows_without_accessing_store(self) -> None:
        rows = DataFrame({"event": ["活動"]})
        store = Mock(spec=ArtifactStore)

        with MatchRowsStrategy(store).prepare(rows, TokenCapacityDecision.FITS) as result:
            self.assertIs(result, rows)
        store.materialize.assert_not_called()

    def test_does_not_fit_materializes_one_complete_batch(self) -> None:
        records = [{"event": "活動", "row_id": index} for index in range(100)]
        rows = DataFrame(records)
        directory = Path(self.enterContext(TemporaryDirectory()))
        strategy = MatchRowsStrategy(JsonlArtifactStore(directory))

        with strategy.prepare(rows, TokenCapacityDecision.DOES_NOT_FIT) as result:
            self.assertIsInstance(result, ArtifactRef)
            self.assertEqual(result.row_count, 100)
            self.assertEqual(list(directory.iterdir()), [result.path])
            with result.path.open(encoding="utf-8") as file:
                self.assertEqual([json.loads(line) for line in file], records)
        self.assertEqual(list(directory.iterdir()), [])


class MatchRowsStrategyAsyncCallerTests(IsolatedAsyncioTestCase):
    async def test_caller_can_await_a_read_inside_the_scope(self) -> None:
        directory = Path(self.enterContext(TemporaryDirectory()))
        strategy = MatchRowsStrategy(JsonlArtifactStore(directory))
        rows = DataFrame({"event": ["活動"]})

        async def read_after_yielding(path: Path) -> dict[str, str]:
            await asyncio.sleep(0)
            with path.open(encoding="utf-8") as file:
                return json.loads(file.readline())

        with strategy.prepare(rows, TokenCapacityDecision.DOES_NOT_FIT) as result:
            self.assertIsInstance(result, ArtifactRef)
            self.assertEqual(await read_after_yielding(result.path), {"event": "活動"})
        self.assertFalse(result.path.exists())
