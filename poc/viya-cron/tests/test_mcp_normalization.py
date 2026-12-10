"""Verify the SWAT adapter and framework-neutral MCP normalization contract."""

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
import math
import unittest
from unittest.mock import Mock

import numpy as np
from pandas import DataFrame, NA, NaT, Timestamp
from swat import option_context
from swat.cas.rest.table import REST_CASTable
from swat.cas.transformers import ctb2tabular

from viya_cron.integration.table.gateway import FetchTable
from viya_cron.windows_llm.presentation.mcp_server.normalization.mappers.swat import SwatFetchMapper
from viya_cron.windows_llm.presentation.mcp_server.normalization.normalizer import CanonicalRecordsNormalizer
from viya_cron.windows_llm.presentation.mcp_server.normalization.pipeline import NormalizationPipeline
from viya_cron.windows_llm.presentation.mcp_server.normalization.policy import CanonicalPolicy
from viya_cron.windows_llm.presentation.mcp_server.normalization.primitives import JsonEncoder
from viya_cron.windows_llm.presentation.mcp_server.normalization.types import (
    ColumnEvidence, ColumnRule, DateEncoding, LogicalType, MappedBlock, MappedTable,
    NormalizationError, Records, TimestampValue,
)


class NormalizationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.normalizer = CanonicalRecordsNormalizer()
        self.encoder = JsonEncoder()

    def normalize(
        self, columns: tuple[ColumnEvidence, ...], row: tuple[object, ...],
        *, policy: CanonicalPolicy | None = None, table: str = "table",
    ) -> Records:
        return self.normalizer.normalize(
            MappedTable("lib", table, (MappedBlock(columns, (row,)),)),
            policy=policy if policy is not None else CanonicalPolicy(),
            encoder=self.encoder,
        )

    def test_keeps_canonical_scalars_native_temporals_and_json_containers(self) -> None:
        nano = TimestampValue(datetime(2026, 1, 5, 12, 34, 56, 123456, timezone(timedelta(hours=8))), 789)
        cases = (
            ("00123", "00123"), ("", ""), (0, 0), (1, 1), (True, True), (False, False),
            (9223372036854775806, 9223372036854775806), (1.2345678901234567, 1.2345678901234567),
            (None, None), (date(2026, 1, 5), "2026-01-05"),
            (time(12, 34, 56), "12:34:56"), (time(12, 34, 56, 123456), "12:34:56.123456"),
            (time(12, 34, 56, tzinfo=timezone(timedelta(hours=8))), "12:34:56+08:00"),
            (datetime(2026, 1, 5), "2026-01-05T00:00:00.000000000"),
            (datetime(2026, 1, 5, tzinfo=timezone.utc), "2026-01-05T00:00:00.000000000Z"),
            (nano, "2026-01-05T12:34:56.123456789+08:00"),
            ({"items": [1, "20260105.0", None]}, {"items": [1, "20260105.0", None]}),
        )
        for raw, expected in cases:
            with self.subTest(raw=raw):
                result = self.normalize((ColumnEvidence("cell"),), (raw,)).rows[0]["cell"]
                self.assertIs(type(result), type(expected))
                self.assertEqual(result, expected)

    def test_only_a_scoped_encoding_rule_interprets_calendar_digits(self) -> None:
        schema = (ColumnEvidence("report_date", "double", "YYMMDD10."),)
        policy = CanonicalPolicy({
            ("lib", "table", "report_date"): ColumnRule(LogicalType.DATE, DateEncoding.YYYYMMDD),
        })
        for raw in (20260105, 20260105.0, "20260105", "20260105.0", "2026-01-05"):
            with self.subTest(raw=raw):
                actual = self.normalize(schema, (raw,), policy=policy).rows[0]["report_date"]
                self.assertEqual(actual, "2026-01-05")
                unknown = self.normalize(schema, (raw,), policy=policy, table="other").rows[0]["report_date"]
                self.assertIs(type(unknown), type(raw))
                self.assertEqual(unknown, raw)
        for raw in (20260230.0, 20260105.5, "20260105.1", True):
            with self.subTest(raw=raw), self.assertRaisesRegex(NormalizationError, "invalid YYYYMMDD"):
                self.normalize(schema, (raw,), policy=policy)

    def test_date_semantics_and_source_encoding_are_independent(self) -> None:
        policy = CanonicalPolicy()
        native = ColumnEvidence("cell", "date")
        numeric = ColumnEvidence("cell", "double")
        self.assertEqual(policy.resolve_column("lib", "table", "cell", [native]), ColumnRule(LogicalType.DATE))
        for evidence in ([native, numeric], [native, ColumnEvidence("cell")]):
            self.assertEqual(policy.resolve_column("lib", "table", "cell", evidence), ColumnRule())
        result = self.normalize((native,), (20260105.0,))
        self.assertEqual(result.rows, [{"cell": 20260105.0}])

    def test_source_evidence_distinguishes_missing_from_invalid_numeric_values(self) -> None:
        trusted = (ColumnEvidence("cell", "double", numeric_missing_as_nan=True),)
        self.assertEqual(self.normalize(trusted, (float("nan"),)).rows, [{"cell": None}])
        for invalid in (float("nan"), float("inf"), -float("inf"), Decimal("1"), b"abc",
                        {"cell": [float("nan")]}, {1: "value"}):
            with self.subTest(invalid=invalid), self.assertRaises(NormalizationError):
                self.normalize((ColumnEvidence("cell"),), (invalid,))

    def test_pipeline_passes_mapped_input_and_injected_components_to_normalizer(self) -> None:
        source, policy, encoder = object(), Mock(), Mock()
        mapped = MappedTable("lib", "table", ())
        mapper = Mock()
        mapper.map.return_value = mapped
        normalizer = Mock()
        normalizer.normalize.return_value = Records([], [])
        pipeline = NormalizationPipeline(mapper=mapper, normalizer=normalizer, policy=policy, encoder=encoder)

        self.assertIs(pipeline.normalize(source), normalizer.normalize.return_value)
        mapper.map.assert_called_once_with(source)
        normalizer.normalize.assert_called_once_with(mapped, policy=policy, encoder=encoder)


class SwatMapperTests(unittest.TestCase):
    def setUp(self) -> None:
        self.mapper = SwatFetchMapper()
        self.pipeline = NormalizationPipeline(
            mapper=self.mapper, normalizer=CanonicalRecordsNormalizer(),
            policy=CanonicalPolicy(), encoder=JsonEncoder(),
        )

    def test_uses_metadata_and_values_from_the_real_swat_rest_decoder(self) -> None:
        day = (date(2026, 1, 5) - date(1960, 1, 1)).days
        table = REST_CASTable({
            "name": "fetch", "schema": [
                {"name": "numeric", "type": "double", "width": 8},
                {"name": "character", "type": "varchar", "width": 12},
                {"name": "missing", "type": "double", "width": 8},
                {"name": "number", "type": "int64", "width": 8},
                {"name": "classic_date", "type": "double", "format": "YYMMDD10.", "width": 8},
                {"name": "native_date", "type": "date", "width": 4},
            ],
            "rows": [[20260105.0, "20260105.0", None, -(2**63), day, day]],
        })
        with option_context("cas.dataset.format", "dataframe:sas"):
            frame = ctb2tabular(table)
        fetched = FetchTable("lib", "table", (frame,))
        block = self.mapper.map(fetched).blocks[0]
        self.assertIs(type(block.rows[0][0]), float)
        self.assertTrue(math.isnan(block.rows[0][2]))
        self.assertTrue(block.columns[2].numeric_missing_as_nan)
        self.assertTrue(block.columns[3].numeric_missing_as_nan)
        self.assertEqual(block.columns[4].source_format, "YYMMDD10.")
        self.assertEqual(self.pipeline.normalize(fetched).rows, [{
            "numeric": 20260105.0, "character": "20260105.0", "missing": None, "number": None,
            "classic_date": "2026-01-05", "native_date": "2026-01-05",
        }])

    def test_preserves_offset_and_nanoseconds_and_adapts_explicit_missing_scalars(self) -> None:
        frame = DataFrame({
            "at": [Timestamp("2026-01-05T12:34:56.123456789+08:00")],
            "missing": [NA], "missing_at": [NaT], "flag": [np.bool_(True)],
        })
        fetched = FetchTable("lib", "table", (frame,))
        first, *rest = self.mapper.map(fetched).blocks[0].rows[0]
        self.assertEqual(first.nanosecond_remainder, 789)
        self.assertEqual(first.value.utcoffset(), timedelta(hours=8))
        self.assertEqual(rest, [None, None, True])
        self.assertEqual(self.pipeline.normalize(fetched).rows[0]["at"], "2026-01-05T12:34:56.123456789+08:00")
        self.assertEqual(frame.iloc[0, 0].nanosecond, 789)

    def test_alignment_keeps_integer_precision_and_handles_empty_or_invalid_columns(self) -> None:
        exact = 9223372036854775806
        blocks = (DataFrame({"id": [exact]}), DataFrame({"label": ["a"]}))
        self.assertEqual(self.pipeline.normalize(FetchTable("lib", "table", blocks)), Records(
            ["id", "label"], [{"id": exact, "label": None}, {"id": None, "label": "a"}],
        ))
        self.assertEqual(self.pipeline.normalize(FetchTable("lib", "table", (), ("id",))), Records(["id"], []))
        self.assertEqual(self.pipeline.normalize(FetchTable("lib", "table", (DataFrame(index=[0]),))), Records([], [{}]))
        for columns in (["id", "id"], [5]):
            with self.subTest(columns=columns), self.assertRaisesRegex(NormalizationError, "unique strings"):
                self.pipeline.normalize(FetchTable("lib", "table", (DataFrame(columns=columns),)))
