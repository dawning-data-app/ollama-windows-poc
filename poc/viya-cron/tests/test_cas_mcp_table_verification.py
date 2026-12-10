"""Verify the fixed Arena source inventory through the opt-in, read-only MCP path."""

import asyncio
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
import unittest

import anyio
import httpx
from mcp import McpError
from mcp.types import CallToolResult, TextContent

from viya_cron.windows_llm.presentation.http_api.dependencies.config import MCPClientConfig
from viya_cron.windows_llm.presentation.http_api.dependencies.providers import open_mcp_session
from viya_cron.windows_llm.table_probe import ARENA_MONTH_TABLES, ARENA_RENTAL_COLUMNS, normalize_arena_date


_FIXED_TABLE = "TAIPEI_ARENA_202601_V2"
_MONTH_COLUMNS = tuple(ARENA_RENTAL_COLUMNS)
_MONTH_DATES = ("租用起始日", "租用結束日")
_LEGACY_COLUMNS = ("event", "vendor", "event_type", "rental_start", "rental_end", "row_id")
_LEGACY_DATES = ("rental_start", "rental_end")
_Q1_BASELINE = dict(zip(_MONTH_DATES, ("20260105.0", "20260111.0"), strict=True))
_OPT_IN = "VIYA_CAS_MCP_TABLE_VERIFICATION"
_SETTINGS = "VIYA_CAS_MCP_VERIFICATION_"
_TOOL_ERRORS = frozenset({"CAS table existence check failed.", "CAS table read failed."})
_CALL_FAILURES = (
    McpError, httpx.HTTPError, OSError, ValueError, RuntimeError,
    anyio.BrokenResourceError, anyio.ClosedResourceError, anyio.EndOfStream,
)
type ToolCall = Callable[[str, dict[str, str]], Awaitable[CallToolResult]]


@dataclass(frozen=True)
class Candidate:
    name: str
    uses: tuple[str, ...]
    missing: str = "來源缺口"


def _candidates() -> tuple[Candidate, ...]:
    candidates = [Candidate(_FIXED_TABLE, ("Q1",))]
    for month, table in ARENA_MONTH_TABLES.items():
        uses = {
            "2026-07": ("Q2", "Q3", "Q5", "Q6 清冊"),
            "2026-08": ("Q2", "Q3", "Q4", "Q6 清冊"),
            "2026-11": ("Q6 清冊及作答來源",),
        }.get(month, ("Q3", "Q6 清冊"))
        missing = "涵蓋不足" if month == "2026-11" else "來源缺口"
        candidates.append(Candidate(table, uses, missing))
    return tuple(candidates)


@dataclass(frozen=True)
class Stage:
    status: str
    seconds: float | None = None
    error: str | None = None


@dataclass(frozen=True)
class DateEvidence:
    json_types: dict[str, int]
    forms: dict[str, int]
    nulls: int
    empty_strings: int
    absent_keys: int
    q1_baseline_number_matches: int
    q1_baseline_wire_literals: list[str]
    finding: str


@dataclass
class TableEvidence:
    name: str
    uses: tuple[str, ...]
    existence: Stage
    read: Stage = Stage("未呼叫")
    columns: list[str] | None = None
    missing_columns: list[str] | None = None
    row_count: int | None = None
    dates: dict[str, DateEvidence | None] | None = None


def _error_summary(error: BaseException) -> str:
    if isinstance(error, BaseExceptionGroup):
        return " / ".join(dict.fromkeys(_error_summary(item) for item in error.exceptions))
    if isinstance(error, httpx.HTTPStatusError):
        return f"HTTP {error.response.status_code}"
    if isinstance(error, (TimeoutError, httpx.TimeoutException)):
        return "逾時"
    if isinstance(error, McpError):
        return f"MCP 錯誤碼 {error.error.code}"
    return type(error).__name__


async def _call(call: ToolCall, tool: str, name: str) -> tuple[float, CallToolResult | None, str | None]:
    started = perf_counter()
    result = None
    error = None
    try:
        result = await call(tool, {"table_name": name})
    except* _CALL_FAILURES as caught:
        error = _error_summary(caught)
    if result is not None and result.isError:
        error = next(
            (item.text for item in result.content
             if isinstance(item, TextContent) and item.text in _TOOL_ERRORS),
            "MCP 工具回報錯誤",
        )
        result = None
    return round(perf_counter() - started, 3), result, error


_JSON_TYPES = {
    type(None): "null",
    bool: "boolean",
    int: "number",
    float: "number",
    str: "string",
    list: "array",
    dict: "object",
}


def _date_form(value: object) -> str:
    if value is None:
        return "null"
    if value == "":
        return "空字串"
    try:
        iso = normalize_arena_date(value)
    except ValueError:
        return "現行作答規則無法判讀"
    if value == iso:
        return "ISO 日期"
    return "現行作答規則可判讀的其他表示"


def _date_evidence(
    rows: list[dict[str, object]], column: str, *, legacy: bool,
    wire_rows: list[object] | None = None,
) -> DateEvidence:
    values = [row[column] for row in rows if column in row]
    types = Counter(_JSON_TYPES.get(type(value), "未知") for value in values)
    forms = Counter(_date_form(value) for value in values)
    alternate_dates = forms["現行作答規則可判讀的其他表示"]
    # Compare the numeric value only after confirming that it was a JSON number.
    baseline = _Q1_BASELINE.get(column) if wire_rows is not None else None
    baseline_matches = 0
    wire_literals = set()
    if baseline is not None:
        for index, row in enumerate(rows):
            value = row.get(column)
            if type(value) not in (int, float) or value != float(baseline):
                continue
            baseline_matches += 1
            wire_row = wire_rows[index] if index < len(wire_rows) else None
            literal = wire_row.get(column) if isinstance(wire_row, dict) else None
            if literal in ((baseline,), (baseline.removesuffix(".0"),)):
                wire_literals.add(literal[0])
    unrecognized = forms["現行作答規則無法判讀"] + forms["空字串"]
    if not values:
        finding = "無樣本"
    elif unrecognized or types["null"] or len(values) != len(rows):
        finding = "待查"
    elif alternate_dates and (legacy or alternate_dates != baseline_matches):
        finding = "待查"
    elif alternate_dates:
        finding = "觀察（符合既有 Q1 數值基線）"
    else:
        finding = "ISO 日期"
    return DateEvidence(
        dict(types), dict(forms), types["null"], forms["空字串"],
        len(rows) - len(values), baseline_matches, sorted(wire_literals), finding,
    )


def _q1_wire_rows(result: CallToolResult, row_count: int) -> list[object]:
    for item in result.content:
        if not isinstance(item, TextContent):
            continue
        try:
            # A tuple distinguishes numeric tokens from JSON strings and arrays.
            payload = json.loads(item.text, parse_int=lambda raw: (raw,), parse_float=lambda raw: (raw,))
        except ValueError:
            continue
        if isinstance(payload, dict) and payload.get("table_name") == _FIXED_TABLE:
            rows = payload.get("rows")
            if isinstance(rows, list) and len(rows) == row_count:
                return rows
    return []


def _inspect_read(table: TableEvidence, result: CallToolResult, seconds: float) -> None:
    payload = result.structuredContent
    if not isinstance(payload, dict) or payload.get("table_name") != table.name:
        table.read = Stage("契約異常", seconds, "缺少結構化回應或回傳表名不符")
        return

    columns, rows = payload.get("columns"), payload.get("rows")
    errors = []
    if isinstance(rows, list):
        table.row_count = len(rows)
    if not isinstance(columns, list) or any(not isinstance(column, str) for column in columns):
        errors.append("columns 須為字串陣列")
        columns = []
    else:
        table.columns = columns
    names = set(columns)
    if len(names) != len(columns):
        errors.append("欄名重複")

    fixed_table = table.name == _FIXED_TABLE
    legacy = fixed_table and set(_LEGACY_COLUMNS) <= names
    required = _LEGACY_COLUMNS if legacy else _MONTH_COLUMNS
    table.missing_columns = [column for column in required if column not in names]
    if table.missing_columns:
        errors.append("缺必要欄位")

    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        errors.append("rows 須為物件陣列")
    else:
        if any(row.keys() != names for row in rows):
            errors.append("列鍵與欄名不符")
        wire_rows = _q1_wire_rows(result, len(rows)) if fixed_table and not legacy else None
        table.dates = {
            column: _date_evidence(
                rows, column, legacy=legacy, wire_rows=wire_rows,
            ) if column in names else None
            for column in (_LEGACY_DATES if legacy else _MONTH_DATES)
        }
    if errors:
        table.read = Stage("契約異常", seconds, "／".join(errors))
    else:
        table.read = Stage("可讀" if rows else "空表", seconds)


async def _verify_tables(call: ToolCall) -> list[TableEvidence]:
    evidence = []
    for candidate in _candidates():
        elapsed, result, error = await _call(call, "cas_table_exists", candidate.name)
        payload = result.structuredContent if result is not None else None
        exists = (
            payload.get("exists")
            if isinstance(payload, dict) and payload.get("table_name") == candidate.name
            else None
        )
        if exists is True:
            existence = Stage("已確認存在", elapsed)
        elif exists is False:
            existence = Stage(candidate.missing, elapsed)
        else:
            existence = Stage("存在性未確認", elapsed, error or "回傳表名或 exists 型別不符")
        table = TableEvidence(candidate.name, candidate.uses, existence)
        if exists is True:
            elapsed, result, error = await _call(call, "read_cas_table", candidate.name)
            if result is None:
                table.read = Stage("未確認", elapsed, error)
            else:
                _inspect_read(table, result, elapsed)
        evidence.append(table)
    return evidence


def _cell(value: object) -> str:
    return str(value).replace("\\", "\\\\").replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def _date_cell(dates: dict[str, DateEvidence | None] | None) -> str:
    if dates is None:
        return "—"
    parts = []
    for column, evidence in dates.items():
        if evidence is None:
            parts.append(f"{column} 缺欄")
            continue
        types = "、".join(f"{kind} {count}" for kind, count in evidence.json_types.items())
        literals = "、".join(evidence.q1_baseline_wire_literals)
        note = f"（同次 JSON {literals}）" if literals else ""
        parts.append(
            f"{column} {types or '無樣本'}，null {evidence.nulls}，"
            f"空字串 {evidence.empty_strings}，缺列鍵 {evidence.absent_keys}，{evidence.finding}{note}"
        )
    return "／".join(parts)


def _write_report(output: Path, run: dict[str, object], tables: list[TableEvidence]) -> None:
    heading = [
        "# Q1–Q6 真實 CAS 逐表唯讀驗證",
        "",
        *(f"- {key} {_cell(value)}" for key, value in run.items()),
        "",
        "| 表名 | 用途 | 存在性（秒） | 讀取（秒） | 回傳欄位／缺欄 | 筆數 | 日期 | 失敗階段與錯誤 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    rows = []
    for table in tables:
        existence, read = table.existence, table.read
        errors = "／".join(
            f"{stage} {result.error}" for stage, result in (("查存在", existence), ("讀取", read))
            if result.error
        )
        columns = "、".join(table.columns or ()) or "—"
        if table.missing_columns:
            columns += "／缺欄 " + "、".join(table.missing_columns)
        stages = [
            f"{stage.status}／{stage.seconds:.3f}" if stage.seconds is not None else stage.status
            for stage in (existence, read)
        ]
        cells = (
            table.name, "、".join(table.uses), *stages,
            columns, "—" if table.row_count is None else table.row_count,
            _date_cell(table.dates), errors or "—",
        )
        rows.append("| " + " | ".join(map(_cell, cells)) + " |")

    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as temporary:
        staging = Path(temporary)
        markdown = staging / "results.md"
        evidence = staging / "evidence.json"
        markdown.write_text("\n".join(heading + rows) + "\n", encoding="utf-8")
        evidence.write_text(
            json.dumps({"run": run, "tables": [asdict(table) for table in tables]},
                       ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        evidence.replace(output / evidence.name)
        markdown.replace(output / markdown.name)


class CASTableVerificationTests(unittest.IsolatedAsyncioTestCase):
    async def test_all_twelve_tables_keep_order_and_call_counts(self) -> None:
        calls = []

        async def call(tool, arguments):
            calls.append((tool, arguments))
            name = arguments["table_name"]
            if tool == "cas_table_exists":
                return _result(table_name=name, exists=True)
            return _result(table_name=name, columns=list(_MONTH_COLUMNS), rows=[])

        tables = await _verify_tables(call)
        names = [_FIXED_TABLE, "TAIPEI_ARENA_202601_V2_UTF8_BOM"]
        names.extend(f"TAIPEI_ARENA_2026{month:02d}" for month in range(2, 12))
        self.assertEqual([table.name for table in tables], names)
        self.assertEqual(calls, [
            (tool, {"table_name": name})
            for name in names for tool in ("cas_table_exists", "read_cas_table")
        ])
        self.assertTrue(all(table.read.status == "空表" for table in tables))
        self.assertEqual(tables[0].dates[_MONTH_DATES[0]].finding, "無樣本")

    async def test_missing_wrong_source_and_failures_do_not_prevent_later_reads(self) -> None:
        reads = []

        async def call(tool, arguments):
            name = arguments["table_name"]
            if tool == "cas_table_exists":
                if name.endswith(("202602", "202611")):
                    return _result(table_name=name, exists=False)
                if name.endswith("202603"):
                    return _result(table_name="wrong", exists=True)
                if name.endswith("202604"):
                    return _result(table_name=name, exists=1)
                if name.endswith("202605"):
                    msg = "private-token"
                    raise TimeoutError(msg)
                if name.endswith("202606"):
                    return _result(is_error=True, table_name=name, exists=False)
                return _result(table_name=name, exists=True)
            reads.append(name)
            if name.endswith("202607"):
                return _result(is_error=True, table_name=name)
            if name.endswith("202608"):
                return _result(table_name=name, columns=[_MONTH_DATES[0]], rows=[])
            return _result(table_name=name, columns=list(_MONTH_COLUMNS), rows=[])

        tables = {table.name: table for table in await _verify_tables(call)}
        self.assertEqual(tables["TAIPEI_ARENA_202602"].existence.status, "來源缺口")
        self.assertEqual(tables["TAIPEI_ARENA_202611"].existence.status, "涵蓋不足")
        for month in range(3, 7):
            self.assertEqual(tables[f"TAIPEI_ARENA_2026{month:02d}"].existence.status, "存在性未確認")
        self.assertEqual(tables["TAIPEI_ARENA_202605"].existence.error, "逾時")
        self.assertEqual(tables["TAIPEI_ARENA_202607"].existence.status, "已確認存在")
        self.assertEqual(tables["TAIPEI_ARENA_202607"].read.status, "未確認")
        self.assertEqual(tables["TAIPEI_ARENA_202608"].read.status, "契約異常")
        self.assertIn(_MONTH_DATES[1], tables["TAIPEI_ARENA_202608"].missing_columns)
        self.assertEqual(tables["TAIPEI_ARENA_202608"].row_count, 0)
        self.assertEqual(tables["TAIPEI_ARENA_202610"].read.status, "空表")
        self.assertEqual(reads, [
            _FIXED_TABLE, "TAIPEI_ARENA_202601_V2_UTF8_BOM",
            "TAIPEI_ARENA_202607", "TAIPEI_ARENA_202608", "TAIPEI_ARENA_202609", "TAIPEI_ARENA_202610",
        ])

    def test_date_evidence_does_not_coerce_null_or_json_types(self) -> None:
        table = TableEvidence(_FIXED_TABLE, ("Q1",), Stage("已確認存在"))
        rows = [
            dict.fromkeys(_MONTH_COLUMNS) | dict(zip(_MONTH_DATES, dates, strict=True))
            for dates in ((20260105.0, 20260111.0), ("20260105.0", None), (False, ""))
        ]
        _inspect_read(table, _result(table_name=table.name, columns=list(_MONTH_COLUMNS), rows=rows), 0.1)
        start, end = (table.dates[column] for column in _MONTH_DATES)
        self.assertEqual(table.read.status, "可讀")
        self.assertEqual(start.json_types, {"number": 1, "string": 1, "boolean": 1})
        self.assertEqual(start.q1_baseline_number_matches, 1)
        self.assertEqual(start.q1_baseline_wire_literals, ["20260105.0"])
        self.assertEqual(start.finding, "待查")
        self.assertEqual(end.nulls, 1)
        self.assertEqual(end.empty_strings, 1)
        _inspect_read(table, _result(table_name=table.name, columns=list(_MONTH_COLUMNS), rows=rows[:1]), 0.1)
        self.assertEqual(table.dates[_MONTH_DATES[0]].finding, "觀察（符合既有 Q1 數值基線）")

    def test_legacy_schema_takes_priority_and_rows_must_match_schema(self) -> None:
        table = TableEvidence(_FIXED_TABLE, ("Q1",), Stage("已確認存在"))
        columns = [*_MONTH_COLUMNS, *_LEGACY_COLUMNS]
        row = dict.fromkeys(columns, "private-business-value")
        row.update(rental_start="2026-01-05", rental_end=20260111)
        _inspect_read(table, _result(table_name=table.name, columns=columns, rows=[row]), 0.1)
        self.assertEqual(tuple(table.dates), _LEGACY_DATES)
        self.assertEqual(table.dates["rental_start"].finding, "ISO 日期")
        self.assertEqual(table.dates["rental_end"].finding, "待查")
        del row["rental_end"]
        _inspect_read(table, _result(table_name=table.name, columns=columns, rows=[row]), 0.1)
        self.assertEqual(table.read.status, "契約異常")
        self.assertEqual(table.dates["rental_end"].absent_keys, 1)
        with TemporaryDirectory() as directory:
            output = Path(directory)
            _write_report(output, {"caslib": "approved"}, [table])
            report = (output / "results.md").read_text(encoding="utf-8")
            evidence = (output / "evidence.json").read_text(encoding="utf-8")
        self.assertNotIn("private-business-value", report + evidence)
        self.assertEqual(json.loads(evidence)["tables"][0]["row_count"], 1)


def _result(*, is_error: bool = False, **payload: object) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text="private-token" if is_error else json.dumps(payload))],
        structuredContent=payload, isError=is_error,
    )


def _required(name: str) -> str:
    value = os.environ.get(name, "")
    if not value.strip():
        raise ValueError(f"缺少必要環境變數 {name}")
    return value


@unittest.skipUnless(os.environ.get(_OPT_IN) == "1", f"set {_OPT_IN}=1 to opt in")
class CASTableVerificationLiveTests(unittest.IsolatedAsyncioTestCase):
    async def test_live_table_verification(self) -> None:
        output = Path(_required(_SETTINGS + "OUTPUT_DIR")).resolve()
        checkout = Path(__file__).resolve().parents[3]
        self.assertFalse(output.is_relative_to(checkout), "報告目錄須在 repo 外")
        caslib = _required(_SETTINGS + "CASLIB")
        deployment = _required(_SETTINGS + "DEPLOYMENT")
        config = MCPClientConfig(
            url=os.environ.get(_SETTINGS + "URL", "http://127.0.0.1:8766/mcp"),
            token=_required("VIYA_CAS_MCP_TOKEN"),
            timeout=float(os.environ.get(_SETTINGS + "TIMEOUT", str(MCPClientConfig.timeout))),
        )
        run = {
            "started_at": datetime.now(UTC).isoformat(),
            "endpoint": config.url,
            "caslib": caslib,
            "deployment": deployment,
            "timeout_seconds": config.timeout,
        }
        # A failed initial handshake prevents a meaningful run. Individual tool
        # operations use separate sessions so a failed read cannot spoil the next table.
        output.mkdir(parents=True, exist_ok=True)
        preflight_error = None
        try:
            async with open_mcp_session(config):
                pass
        except* _CALL_FAILURES as error:
            preflight_error = _error_summary(error)
        if preflight_error:
            self.fail(f"MCP 初始化失敗（{preflight_error}）")

        async def call(tool: str, arguments: dict[str, str]) -> CallToolResult:
            async with open_mcp_session(config) as session:
                async with asyncio.timeout(config.timeout):
                    return await session.call_tool(tool, arguments)

        tables = await _verify_tables(call)
        self.assertEqual(len(tables), 12)
        _write_report(output, run, tables)
