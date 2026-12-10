"""Encode native temporal values and explicitly declared calendar-date encodings."""

from datetime import date, datetime
import re

from .types import NormalizationError


_COMPACT_DATE = re.compile(r"([0-9]{8})(?:\.0)?")
_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def encode_datetime(value: datetime, nanosecond_remainder: int = 0) -> str:
    prefix_and_microseconds = value.replace(tzinfo=None).isoformat(timespec="microseconds")
    suffix = value.isoformat(timespec="microseconds")[len(prefix_and_microseconds):]
    if suffix == "+00:00":
        suffix = "Z"
    return f"{prefix_and_microseconds}{nanosecond_remainder:03d}{suffix}"


def encode_yyyymmdd(value: object) -> str:
    if type(value) is float and value.is_integer():
        value = int(value)
    if type(value) is int and 10_000_000 <= value <= 99_999_999:
        value = str(value)
    if isinstance(value, str):
        compact = _COMPACT_DATE.fullmatch(value)
        if compact:
            digits = compact[1]
            value = f"{digits[:4]}-{digits[4:6]}-{digits[6:]}"
        if _ISO_DATE.fullmatch(value):
            try:
                return date.fromisoformat(value).isoformat()
            except ValueError:
                pass
    raise NormalizationError("invalid YYYYMMDD date")
