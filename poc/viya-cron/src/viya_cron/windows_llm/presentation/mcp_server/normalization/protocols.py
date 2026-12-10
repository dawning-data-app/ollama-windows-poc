"""Contracts for the components of the normalization pipeline."""

from collections.abc import Sequence
from typing import Never, Protocol

from .types import ColumnEvidence, ColumnRule, JSONValue, MappedTable, Records


class FetchMapper[FetchInput](Protocol):
    def map(self, fetched: FetchInput) -> MappedTable:
        ...


class Policy(Protocol):
    def resolve_column(
        self, caslib: str, table: str, column: str, evidence: Sequence[ColumnEvidence]
    ) -> ColumnRule:
        ...

    def prepare_value(self, value: object, evidence: ColumnEvidence) -> object:
        ...

    def reject_value(self, *, column: str, reason: str) -> Never:
        ...


class Encoder(Protocol):
    def encode(self, value: object, rule: ColumnRule) -> JSONValue:
        ...


class RecordsNormalizer(Protocol):
    def normalize(self, table: MappedTable, *, policy: Policy, encoder: Encoder) -> Records:
        ...
