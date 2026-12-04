"""Scoped storage for a complete batch of CAS matches."""

from contextlib import AbstractContextManager
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from viya_cron.windows_llm.searcher import MatchRows


@dataclass(frozen=True)
class ArtifactRef:
    """A local absolute path and row count, valid during materialization."""

    path: Path
    row_count: int


class ArtifactStore(Protocol):
    def materialize(self, rows: MatchRows) -> AbstractContextManager[ArtifactRef]:
        """Keep one batch readable until the caller exits the context."""
        ...
