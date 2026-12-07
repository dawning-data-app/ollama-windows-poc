"""Read one CAS table and describe the source of the returned rows."""

from dataclasses import dataclass
from datetime import date
from typing import Protocol

from pandas import DataFrame

from viya_cron.windows_llm.adapter import Adapter
from viya_cron.windows_llm.searcher import Searcher


RENTAL_COLUMNS = (
    "event", "vendor", "event_type", "rental_start", "rental_end", "row_id", "source_month",
)
POC_SOURCE_MONTHS = tuple(f"2026-{month:02d}" for month in range(1, 11))


@dataclass(frozen=True, eq=False)
class CASTableProbeResult:
    caslib: str | None
    table_name: str
    matched_rows: DataFrame


@dataclass(frozen=True, eq=False)
class CASTableReadResult:
    caslib: str | None
    table_name: str
    rows: DataFrame


class TableProbe(Protocol):
    def probe(
        self, *, caslib: str, table_name: str, keyword: str
    ) -> CASTableProbeResult:
        """Return the requested table source and its matching rows."""
        ...


class TableReadProbe(Protocol):
    def read_table(self, *, caslib: str, table_name: str) -> CASTableReadResult:
        """Return all rows and the observed schema for the approved table."""
        ...


@dataclass(frozen=True)
class RentalRow:
    event: str
    vendor: str
    event_type: str
    start: date
    end: date
    row_id: str
    source_month: str


def parse_rental_rows(frame: DataFrame) -> tuple[RentalRow, ...]:
    """Validate rows from the fixed January–October 2026 POC source."""
    if not frame.columns.is_unique or not set(RENTAL_COLUMNS).issubset(frame.columns):
        raise ValueError("Rental table lacks unique required columns.")

    rows = []
    seen_ids = set()
    for values in frame.loc[:, list(RENTAL_COLUMNS)].itertuples(index=False, name=None):
        if not all(isinstance(value, str) and value.strip() for value in values):
            raise ValueError("Rental row fields must be nonblank strings.")
        event, vendor, event_type, start_text, end_text, row_id, source_month = values
        start = date.fromisoformat(start_text)
        end = date.fromisoformat(end_text)
        if (
            start.isoformat() != start_text
            or end.isoformat() != end_text
            or start > end
            or source_month not in POC_SOURCE_MONTHS
            or start_text[:7] != source_month
            or end_text[:7] != source_month
        ):
            raise ValueError("Rental dates must be ordered ISO dates within the source month.")
        if row_id in seen_ids:
            raise ValueError("Rental row IDs must be unique.")
        seen_ids.add(row_id)
        rows.append(RentalRow(event, vendor, event_type, start, end, row_id, source_month))
    return tuple(rows)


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
