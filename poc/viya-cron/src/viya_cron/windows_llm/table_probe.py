"""Query one CAS table and return the requested source with the matching rows."""

from dataclasses import dataclass
from typing import Protocol

from pandas import DataFrame

from viya_cron.windows_llm.adapter import Adapter
from viya_cron.windows_llm.searcher import Searcher


@dataclass(frozen=True, eq=False)
class CASTableProbeResult:
    caslib: str
    table_name: str
    matched_rows: DataFrame


class TableProbe(Protocol):
    def probe(
        self, *, caslib: str, table_name: str, keyword: str
    ) -> CASTableProbeResult:
        """Return the requested table source and its matching rows."""
        ...


class CASTableProbe(TableProbe):
    def __init__(self, adapter: Adapter, searcher: Searcher) -> None:
        self._adapter = adapter
        self._searcher = searcher

    def probe(
        self, *, caslib: str, table_name: str, keyword: str
    ) -> CASTableProbeResult:
        table = self._adapter.fetch(table_name, caslib=caslib)
        matched_rows = self._searcher.search(table, keyword)
        return CASTableProbeResult(
            caslib=caslib, table_name=table_name, matched_rows=matched_rows
        )
