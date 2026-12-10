"""Adapt SWAT fetch blocks without allowing pandas to coerce values across blocks."""

from datetime import date, datetime, time

import numpy as np
from pandas import DataFrame, NA, NaT, Timestamp
from swat import SASDataFrame

from viya_cron.integration.table.gateway import FetchTable

from ..protocols import FetchMapper
from ..types import ColumnEvidence, MappedBlock, MappedTable, TimestampValue, UnmappedValue


class SwatFetchMapper(FetchMapper[FetchTable]):
    def map(self, fetched: FetchTable) -> MappedTable:
        blocks = tuple(self._map_block(frame) for frame in fetched.blocks)
        if not blocks:
            blocks = (MappedBlock(tuple(ColumnEvidence(name) for name in fetched.empty_columns), ()),)
        return MappedTable(fetched.caslib, fetched.name, blocks)

    def _map_block(self, frame: DataFrame) -> MappedBlock:
        # Series arrays keep date and integer scalars even when other columns have floats.
        arrays = [series.array for _, series in frame.items()]
        columns = tuple(
            self._column_evidence(frame, name, getattr(array.dtype, "kind", None))
            for name, array in zip(frame.columns, arrays, strict=True)
        )
        rows = tuple(
            tuple(self._map_value(array[row]) for array in arrays)
            for row in range(len(frame.index))
        )
        return MappedBlock(columns, rows)

    @staticmethod
    def _column_evidence(frame: DataFrame, name: object, storage_kind: str | None) -> ColumnEvidence:
        spec = frame.colinfo.get(name) if isinstance(frame, SASDataFrame) else None
        if spec is None:
            return ColumnEvidence(name)
        # SWAT's CAS numeric transformer uses float NaN for these numeric missing paths.
        numeric_missing_as_nan = storage_kind == "f" and spec.dtype in {"double", "int32", "int64"}
        return ColumnEvidence(name, spec.dtype, spec.format or None, numeric_missing_as_nan)

    @staticmethod
    def _map_value(value: object) -> object:
        if value is NA or value is NaT:
            return None
        if isinstance(value, Timestamp):
            return TimestampValue(value.to_pydatetime(warn=False), value.nanosecond)
        if isinstance(value, np.bool_):
            return bool(value)
        if isinstance(value, np.integer):
            return int(value)
        if isinstance(value, np.floating):
            native = float(value)
            if np.isfinite(value) and type(value)(native) != value:
                return UnmappedValue("floating-point value cannot be mapped without precision loss")
            return native
        if isinstance(value, np.str_):
            return str(value)
        if value is None or type(value) in (bool, int, float, str, list, dict, date, datetime, time):
            return value
        return UnmappedValue("unsupported cell type")
