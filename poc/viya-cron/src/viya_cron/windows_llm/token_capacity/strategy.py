"""Deliver batches of CAS matches according to token capacity."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from viya_cron.windows_llm.artifact_store import ArtifactRef, ArtifactStore
from viya_cron.windows_llm.artifact_store.json import JsonArtifactBatch, JsonArtifactStore
from viya_cron.windows_llm.searcher import MatchRows

from .policy import TokenCapacityDecision


class MatchRowsStrategy:
    def __init__(self, store: ArtifactStore[MatchRows]) -> None:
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
    def __init__(self, directory: Path) -> None:
        self._store = JsonArtifactStore(directory)

    @contextmanager
    def prepare(
        self, text: str, *, row_count: int, decision: TokenCapacityDecision
    ) -> Iterator[str | ArtifactRef]:
        """Deliver prepared JSON according to the caller's capacity decision."""
        if decision is TokenCapacityDecision.FITS:
            yield text
        elif decision is TokenCapacityDecision.DOES_NOT_FIT:
            with self._store.materialize(JsonArtifactBatch(text=text, row_count=row_count)) as reference:
                yield reference
        else:
            raise ValueError("Expected a token capacity decision.")
