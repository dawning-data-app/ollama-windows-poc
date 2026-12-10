"""Source-neutral inputs, rules, and results for table normalization."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


type JSONValue = bool | int | float | str | None | list[JSONValue] | dict[str, JSONValue]


class LogicalType(StrEnum):
    UNKNOWN = "unknown"
    DATE = "date"
    DATETIME = "datetime"
    TIME = "time"


class DateEncoding(StrEnum):
    YYYYMMDD = "YYYYMMDD"


@dataclass(frozen=True)
class ColumnRule:
    logical_type: LogicalType = LogicalType.UNKNOWN
    date_encoding: DateEncoding | None = None


@dataclass(frozen=True)
class TimestampValue:
    value: datetime
    nanosecond_remainder: int


@dataclass(frozen=True)
class UnmappedValue:
    reason: str


@dataclass(frozen=True)
class ColumnEvidence:
    name: object
    source_type: str | None = None
    source_format: str | None = None
    numeric_missing_as_nan: bool = False


@dataclass(frozen=True)
class MappedBlock:
    columns: tuple[ColumnEvidence, ...]
    rows: tuple[tuple[object, ...], ...]


@dataclass(frozen=True)
class MappedTable:
    caslib: str
    name: str
    blocks: tuple[MappedBlock, ...]


@dataclass
class Records:
    columns: list[str]
    rows: list[dict[str, JSONValue]]


class NormalizationError(ValueError):
    """A failure with a diagnostic that excludes the original cell value."""

    def __init__(self, reason: str, *, column: str | None = None) -> None:
        self.reason = reason
        super().__init__(reason if column is None else f"{column!r}: {reason}")
