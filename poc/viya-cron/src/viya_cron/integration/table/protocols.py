"""Read and write interfaces for CAS tables."""

from collections.abc import Sequence
from typing import Protocol

from pandas import DataFrame


class Reader(Protocol):
    def exists(self, name: str, *, caslib: str) -> bool:
        """Return whether the named memory table is visible to the session."""
        ...

    def list_tables(self, *, caslib: str) -> list[str]:
        """Return the names of visible memory tables in the caslib."""
        ...

    def read(
        self,
        name: str,
        *,
        caslib: str,
        columns: Sequence[str] | None = None,
        where: str | None = None,
        limit: int | None = None,
    ) -> DataFrame:
        """Read matching rows locally. CAS determines row order."""
        ...


class Writer(Protocol):
    def write(
        self, name: str, data: DataFrame, *, caslib: str, replace: bool = False
    ) -> None:
        """Create or explicitly replace a session-scoped table."""
        ...


class Promoter(Protocol):
    def promote(self, name: str, *, caslib: str, target: str) -> None:
        """Promote a session table to a new global name in the same caslib."""
        ...

    def is_global(self, name: str, *, caslib: str) -> bool:
        """Return whether the visible table has global scope."""
        ...
