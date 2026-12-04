"""Verify the OpenCode parts produced from both scoped Strategy outcomes."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock
from urllib.parse import quote

from pandas import DataFrame

from viya_cron.windows_llm.artifact_store import ArtifactRef
from viya_cron.windows_llm.artifact_store.jsonl import JsonlArtifactStore
from viya_cron.windows_llm.context_builder import ContextBuilder
from viya_cron.windows_llm.opencode_agent.context_builder import (
    OpenCodeContextBuilder,
    OpenCodeContextPart,
)
from viya_cron.windows_llm.token_capacity.context_budget import ContextBudget
from viya_cron.windows_llm.token_capacity.policy import (
    TokenCapacityDecision,
    TokenCapacityPolicy,
)
from viya_cron.windows_llm.token_capacity.strategy import MatchRowsStrategy
from viya_cron.windows_llm.tokenizer.protocols import Tokenizer


class OpenCodeContextBuilderTests(TestCase):
    def setUp(self) -> None:
        directory = Path(self.enterContext(TemporaryDirectory())) / "命中 列"
        directory.mkdir()
        self.strategy = MatchRowsStrategy(JsonlArtifactStore(directory))
        self.builder: ContextBuilder[OpenCodeContextPart] = OpenCodeContextBuilder()
        self.tokenizer = Mock(spec=Tokenizer)
        self.tokenizer.count_tokens.return_value = 10
        self.rows = DataFrame({"event": ['活動 "甲"\n第一場', "活動乙"], "count": [1, 2]})
        self.rows_json = self.rows.to_json(orient="records", force_ascii=False, indent=2)

    def _decide(self, context_window: int) -> TokenCapacityDecision:
        budget = ContextBudget(
            context_window=context_window,
            system_tokens=0,
            question_tokens=0,
            reserved_output_tokens=0,
            runtime_overhead_tokens=0,
            safety_margin=0,
        )
        return TokenCapacityPolicy.evaluate(
            remaining_tokens=budget.available_tokens,
            required_tokens=self.tokenizer.count_tokens(self.rows_json),
        )

    def test_fits_reuses_the_exact_string_counted_by_the_tokenizer(self) -> None:
        decision = self._decide(context_window=10)
        self.assertIs(decision, TokenCapacityDecision.FITS)

        with self.strategy.prepare(self.rows, decision) as prepared:
            self.assertIs(prepared, self.rows)
            part = self.builder.build(self.rows_json)

        self.tokenizer.count_tokens.assert_called_once_with(self.rows_json)
        counted_text = self.tokenizer.count_tokens.call_args.args[0]
        self.assertEqual(part, {"type": "text", "text": counted_text})
        assert part["type"] == "text"
        self.assertIs(part["text"], counted_text)
        self.assertIn("\n", part["text"])
        self.assertIn(r"\n", part["text"])
        self.assertEqual(json.loads(part["text"]), self.rows.to_dict(orient="records"))

    def test_does_not_fit_builds_an_encoded_uri_for_the_scoped_file(self) -> None:
        decision = self._decide(context_window=9)
        self.assertIs(decision, TokenCapacityDecision.DOES_NOT_FIT)

        with self.strategy.prepare(self.rows, decision) as prepared:
            self.assertIsInstance(prepared, ArtifactRef)
            part = self.builder.build(prepared)
            path = prepared.path
            self.assertEqual(
                part,
                {
                    "type": "file",
                    "mime": "text/plain",
                    "filename": path.name,
                    "url": path.as_uri(),
                },
            )
            assert part["type"] == "file"
            self.assertTrue(part["url"].startswith("file://"))
            self.assertIn(quote("命中 列"), part["url"])
            lines = path.read_text(encoding="utf-8").splitlines()
            self.assertEqual([json.loads(line) for line in lines], json.loads(self.rows_json))

        self.tokenizer.count_tokens.assert_called_once_with(self.rows_json)
        self.assertFalse(path.exists())

    def test_file_scope_cleans_up_when_the_caller_raises(self) -> None:
        decision = self._decide(context_window=9)

        with self.assertRaisesRegex(RuntimeError, "caller failed"):
            with self.strategy.prepare(self.rows, decision) as prepared:
                self.assertIsInstance(prepared, ArtifactRef)
                self.builder.build(prepared)
                path = prepared.path
                self.assertTrue(path.is_file())
                raise RuntimeError("caller failed")

        self.assertFalse(path.exists())
