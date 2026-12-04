"""Deliver batches of CAS matches according to token capacity."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from viya_cron.windows_llm.artifact_store import ArtifactRef, ArtifactStore
from viya_cron.windows_llm.artifact_store.json import materialize_json
from viya_cron.windows_llm.match_rows_json import MatchRowsJsonEncoder
from viya_cron.windows_llm.searcher import MatchRows
from viya_cron.windows_llm.tokenizer.protocols import Tokenizer

from .policy import TokenCapacityDecision, TokenCapacityPolicy


class MatchRowsStrategy:
    def __init__(self, store: ArtifactStore) -> None:
        self._store = store

    @contextmanager
    def prepare(
        self, rows: MatchRows, decision: TokenCapacityDecision
    ) -> Iterator[MatchRows | ArtifactRef]:
        """Keep the original rows or a temporary reference available in scope."""
        if decision is TokenCapacityDecision.FITS:
            yield rows
        elif decision is TokenCapacityDecision.DOES_NOT_FIT:
            with self._store.materialize(rows) as reference:
                yield reference
        else:
            raise ValueError("Expected a token capacity decision.")


class JsonMatchRowsStrategy:
    def __init__(self, tokenizer: Tokenizer, directory: Path) -> None:
        self._tokenizer = tokenizer
        self._directory = directory.absolute()

    @contextmanager
    def prepare(
        self, rows: MatchRows, *, remaining_tokens: int
    ) -> Iterator[str | ArtifactRef]:
        """Keep the exact counted text or its temporary file available in scope."""
        row_count = len(rows.index)
        text = MatchRowsJsonEncoder.encode(rows)
        decision = TokenCapacityPolicy.evaluate(
            remaining_tokens=remaining_tokens,
            required_tokens=self._tokenizer.count_tokens(text),
        )
        if decision is TokenCapacityDecision.FITS:
            yield text
        else:
            with materialize_json(self._directory, text, row_count) as reference:
                yield reference
