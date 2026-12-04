"""Choose how to expose a batch after the caller checks token capacity."""

from collections.abc import Iterator
from contextlib import contextmanager

from viya_cron.windows_llm.artifact_store import ArtifactRef, ArtifactStore
from viya_cron.windows_llm.searcher import MatchRows

from .policy import TokenCapacityDecision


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
