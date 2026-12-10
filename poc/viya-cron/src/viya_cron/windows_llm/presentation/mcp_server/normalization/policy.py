"""Resolve trusted column rules and decide how to handle source evidence."""

from collections.abc import Mapping, Sequence
import math
from typing import Never

from .protocols import Policy
from .types import ColumnEvidence, ColumnRule, LogicalType, NormalizationError, UnmappedValue


class CanonicalPolicy(Policy):
    def __init__(self, overrides: Mapping[tuple[str, str, str], ColumnRule] | None = None) -> None:
        self._overrides = dict(overrides or {})

    def resolve_column(
        self, caslib: str, table: str, column: str, evidence: Sequence[ColumnEvidence]
    ) -> ColumnRule:
        override = self._overrides.get((caslib, table, column))
        if override is not None:
            return override

        source_types = {item.source_type for item in evidence}
        for logical_type in (LogicalType.DATE, LogicalType.DATETIME, LogicalType.TIME):
            if source_types == {logical_type.value}:
                return ColumnRule(logical_type)
        # A SAS display format alone never authorizes a calendar-digit encoding.
        return ColumnRule()

    def prepare_value(self, value: object, evidence: ColumnEvidence) -> object:
        if isinstance(value, UnmappedValue):
            raise NormalizationError(value.reason)
        if type(value) is float:
            if math.isnan(value):
                if evidence.numeric_missing_as_nan:
                    return None
                raise NormalizationError("NaN has no verified missing-value evidence")
            if not math.isfinite(value):
                raise NormalizationError("infinite numeric value")
        return value

    def reject_value(self, *, column: str, reason: str) -> Never:
        raise NormalizationError(reason, column=column) from None
