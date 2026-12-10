"""Apply a policy and encoder to source-neutral table blocks."""

from .primitives import validate_json
from .protocols import Encoder, Policy, RecordsNormalizer
from .types import ColumnEvidence, JSONValue, MappedTable, NormalizationError, Records


class CanonicalRecordsNormalizer(RecordsNormalizer):
    def normalize(self, table: MappedTable, *, policy: Policy, encoder: Encoder) -> Records:
        by_column: dict[str, list[ColumnEvidence]] = {}
        for block in table.blocks:
            seen: set[str] = set()
            for evidence in block.columns:
                name = evidence.name
                if not isinstance(name, str) or name in seen:
                    raise NormalizationError("CAS column names must be unique strings within a fetch block")
                seen.add(name)
                by_column.setdefault(name, []).append(evidence)

        columns = list(by_column)
        rules = {
            name: policy.resolve_column(table.caslib, table.name, name, evidence)
            for name, evidence in by_column.items()
        }
        rows: list[dict[str, JSONValue]] = []
        for block in table.blocks:
            for mapped_row in block.rows:
                if len(mapped_row) != len(block.columns):
                    raise NormalizationError("row values do not match the fetch columns")
                row: dict[str, JSONValue] = dict.fromkeys(columns)
                for evidence, value in zip(block.columns, mapped_row, strict=True):
                    name = evidence.name
                    assert isinstance(name, str)  # Validated before resolving the column rules.
                    try:
                        encoded = encoder.encode(policy.prepare_value(value, evidence), rules[name])
                        validate_json(encoded)
                    except NormalizationError as error:
                        policy.reject_value(column=name, reason=error.reason)
                    row[name] = encoded
                rows.append(row)
        return Records(columns, rows)
