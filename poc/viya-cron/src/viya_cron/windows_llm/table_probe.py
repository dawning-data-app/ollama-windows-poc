"""Define CAS rental-table reads and validate the rows used for answers."""

from dataclasses import dataclass
from datetime import date
import re
from typing import Protocol, runtime_checkable

from pandas import DataFrame

from viya_cron.windows_llm.adapter import Adapter
from viya_cron.windows_llm.searcher import Searcher


RENTAL_COLUMNS = (
    "event", "vendor", "event_type", "rental_start", "rental_end", "row_id", "source_month",
)
POC_SOURCE_MONTHS = tuple(f"2026-{month:02d}" for month in range(1, 11))
ARENA_MONTH_TABLES = {
    month: f"TAIPEI_ARENA_{month.replace('-', '')}"
    for month in (*POC_SOURCE_MONTHS, "2026-11")
}
ARENA_MONTH_TABLES["2026-01"] = "TAIPEI_ARENA_202601_V2_UTF8_BOM"
ARENA_RENTAL_COLUMNS = {
    "廠商": "vendor",
    "租用起始日": "rental_start",
    "租用結束日": "rental_end",
    "活動名稱": "event",
    "活動類型": "event_type",
}
_MIDNIGHT = re.compile(r"T00:00:00(?:[.]0+)?$")


class ArenaMonthMissing(LookupError):
    """CAS confirmed that an expected month table is absent."""


@dataclass(frozen=True, eq=False)
class CASTableProbeResult:
    caslib: str
    table_name: str
    matched_rows: DataFrame


@dataclass(frozen=True, eq=False)
class CASTableReadResult:
    caslib: str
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


@runtime_checkable
class ConfiguredTableReadProbe(Protocol):
    def read_configured_table(self, *, caslib: str, table_name: str) -> CASTableReadResult:
        """Read the fixed table approved for this question."""
        ...


def mcp_table_frame(rows: object, columns: object) -> DataFrame:
    """Check that the observed MCP schema describes every returned row."""
    if not isinstance(columns, list) or not all(isinstance(column, str) for column in columns):
        raise ValueError("MCP columns must be a list of strings.")
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError("MCP rows must be a list of records.")
    names = set(columns)
    if len(names) != len(columns) or any(row.keys() != names for row in rows):
        raise ValueError("MCP columns and row keys must agree.")
    return DataFrame(rows, columns=columns, dtype=object)


@runtime_checkable
class ArenaMonthProbe(Protocol):
    def read_arena_month(self, month: str) -> CASTableReadResult:
        """Read the table assigned to the requested month."""
        ...

    def list_arena_months(self) -> tuple[str, ...]:
        """Return confirmed months in the configured CAS library."""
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


def parse_arena_month_rows(frame: DataFrame, month: str) -> tuple[RentalRow, ...]:
    """Normalize the original five fields and assign one ID per observed row."""
    if not frame.columns.is_unique or not ARENA_RENTAL_COLUMNS.keys() <= set(frame.columns):
        raise ValueError("Arena month table lacks unique required columns.")
    canonical = frame.loc[:, list(ARENA_RENTAL_COLUMNS)].rename(columns=ARENA_RENTAL_COLUMNS)
    for column in ("rental_start", "rental_end"):
        canonical[column] = canonical[column].map(_arena_date)
    return parse_rental_rows(
        canonical.assign(
            row_id=[f"{month}:{position}" for position in range(1, len(frame) + 1)],
            source_month=month,
        ),
        expected_month=month,
    )


def _arena_date(value: object) -> str:
    # CAS may return an imported YYYYMMDD number or a formatted date.
    if type(value) is int or (isinstance(value, float) and value.is_integer()):
        value = str(int(value))
    if isinstance(value, date):
        value = value.isoformat()
    if not isinstance(value, str):
        raise ValueError("Invalid arena rental date.")
    text = _MIDNIGHT.sub("", value)
    if re.fullmatch(r"[0-9]{8}|[0-9]{4}-[0-9]{2}-[0-9]{2}", text) is None:
        raise ValueError("Invalid arena rental date.")
    return date.fromisoformat(text).isoformat()


def parse_rental_rows(
    frame: DataFrame, *, expected_month: str | None = None,
) -> tuple[RentalRow, ...]:
    """Validate canonical rows for the legacy source or a requested month."""
    if not frame.columns.is_unique or not set(RENTAL_COLUMNS).issubset(frame.columns):
        raise ValueError("Rental table lacks unique required columns.")

    months = POC_SOURCE_MONTHS if expected_month is None else (expected_month,)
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
            or source_month not in months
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
