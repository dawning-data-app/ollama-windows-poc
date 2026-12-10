"""Encode the permitted JSON scalars and validate JSON container values."""

from datetime import date, datetime, time
import math
from typing import cast

from .protocols import Encoder
from .temporal import encode_datetime, encode_yyyymmdd
from .types import ColumnRule, DateEncoding, JSONValue, LogicalType, NormalizationError, TimestampValue


def validate_json(value: object) -> None:
    """Reject values that JSON encoding could silently coerce."""
    if value is None or type(value) in (str, int, bool):
        return
    if type(value) is float and math.isfinite(value):
        return
    if type(value) is list:
        for item in value:
            validate_json(item)
        return
    if type(value) is dict:
        for key, item in value.items():
            if type(key) is not str:
                raise NormalizationError("JSON object keys must be strings")
            validate_json(item)
        return
    raise NormalizationError("value is not compatible with JSON")


class JsonEncoder(Encoder):
    def encode(self, value: object, rule: ColumnRule) -> JSONValue:
        if value is None:
            return None
        if rule.logical_type is LogicalType.DATE and rule.date_encoding is DateEncoding.YYYYMMDD:
            return value.isoformat() if type(value) is date else encode_yyyymmdd(value)
        if isinstance(value, TimestampValue):
            return encode_datetime(value.value, value.nanosecond_remainder)
        if type(value) is datetime:
            return encode_datetime(value)
        if type(value) in (date, time):
            return value.isoformat()
        # The normalizer validates the encoded value, including existing object cells.
        return cast(JSONValue, value)
