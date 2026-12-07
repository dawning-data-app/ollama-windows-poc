"""Query an approved CAS table through the local read-only MCP service."""

import asyncio
import math
from urllib.parse import urlsplit

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from pandas import DataFrame

from viya_cron.windows_llm.table_probe import (
    ARENA_MONTH_TABLES,
    ArenaMonthMissing,
    CASTableProbeResult,
    CASTableReadResult,
    InvalidArenaMonthData,
    RENTAL_COLUMNS,
    TableProbe,
    TableReadProbe,
)


class MCPTableProbe(TableProbe, TableReadProbe):
    """Use synchronous table interfaces with a loopback MCP endpoint."""

    def __init__(
        self,
        *,
        url: str,
        token: str,
        caslib: str,
        table_name: str,
        timeout: float = 5.0,
    ) -> None:
        port = urlsplit(url).port
        if port is None or port == 0 or url != f"http://127.0.0.1:{port}/mcp":
            raise ValueError("MCP URL must be http://127.0.0.1:<port>/mcp.")
        if (
            not token or not token.isascii() or not token.isprintable()
            or any(char.isspace() for char in token)
        ):
            raise ValueError("MCP Bearer token must be nonblank ASCII without whitespace.")
        if not caslib.strip() or not table_name.strip():
            raise ValueError("Approved CAS library and table names must be nonblank.")
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("MCP timeout must be positive and finite.")
        self._url = url
        self._token = token
        self._caslib = caslib
        self._table_name = table_name
        self._timeout = timeout

    def probe(
        self, *, caslib: str, table_name: str, keyword: str
    ) -> CASTableProbeResult:
        """Return the matching rows and observed schema for the approved table."""
        response, rows = self._query(
            caslib, table_name, "search_cas_table",
            {"keyword": keyword, "table_name": table_name}, "matched_rows",
        )
        columns = response.get("columns", list(rows[0]) if rows else [])
        return CASTableProbeResult(caslib, table_name, self._frame(rows, columns))

    def read_table(self, *, caslib: str, table_name: str) -> CASTableReadResult:
        response, rows = self._query(caslib, table_name, "read_cas_table", {}, "rows")
        frame = self._frame(rows, response.get("columns"))
        if not set(frame.columns).issubset(RENTAL_COLUMNS):
            raise ValueError("MCP full-table response contains unapproved columns.")
        return CASTableReadResult(caslib, table_name, frame)

    def read_arena_month(self, month: str) -> CASTableReadResult:
        table_name = ARENA_MONTH_TABLES[month]
        response = asyncio.run(self._call("read_arena_month", {"month": month}))
        if not isinstance(response, dict) or (
            response.get("caslib"), response.get("table_name")
        ) != (self._caslib, table_name):
            raise ValueError("MCP response must identify the requested arena month table.")

        match response.get("reason"):
            case "source_missing":
                raise ArenaMonthMissing(table_name)
            case "invalid_source_data":
                raise InvalidArenaMonthData(table_name)
            case None:
                pass
            case _:
                raise ValueError("Unrecognized MCP arena month outcome.")

        rows = response.get("rows")
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise ValueError("MCP arena rows must be a list of records.")
        frame = self._frame(rows, response.get("columns"))
        return CASTableReadResult(self._caslib, table_name, frame)

    def list_arena_months(self) -> tuple[str, ...]:
        response = asyncio.run(self._call("list_arena_months", {}))
        if not isinstance(response, dict) or response.get("caslib") != self._caslib:
            raise ValueError("MCP coverage must identify the configured CAS library.")
        tables = response.get("tables")
        if not isinstance(tables, dict) or any(
            month not in ARENA_MONTH_TABLES or table_name != ARENA_MONTH_TABLES[month]
            for month, table_name in tables.items()
        ):
            raise ValueError("MCP coverage must identify the expected arena month tables.")
        return tuple(month for month in ARENA_MONTH_TABLES if month in tables)

    def _query(
        self,
        caslib: str,
        table_name: str,
        tool: str,
        arguments: dict[str, object],
        rows_key: str,
    ) -> tuple[dict[str, object], list[dict[str, object]]]:
        if (caslib, table_name) != (self._caslib, self._table_name):
            raise ValueError("MCP lookup must use the approved CAS table.")
        response = asyncio.run(self._call(tool, arguments))
        if not isinstance(response, dict) or (
            response.get("caslib"), response.get("table_name")
        ) != (caslib, table_name):
            raise ValueError("MCP response must identify the approved CAS table.")

        rows = response.get(rows_key)
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise ValueError(f"MCP {rows_key} must be a list of records.")
        return response, rows

    @staticmethod
    def _frame(rows: list[dict[str, object]], columns: object) -> DataFrame:
        if not isinstance(columns, list) or not all(isinstance(column, str) for column in columns):
            raise ValueError("MCP columns must be a list of strings.")
        column_names = set(columns)
        if len(column_names) != len(columns) or any(row.keys() != column_names for row in rows):
            raise ValueError("MCP columns and matched row keys must agree.")
        return DataFrame(rows, columns=columns, dtype=object)

    async def _call(self, tool: str, arguments: dict[str, object]) -> dict[str, object] | None:
        headers = {"Authorization": f"Bearer {self._token}"}
        async with httpx.AsyncClient(
            headers=headers, timeout=self._timeout, trust_env=False
        ) as transport:
            async with streamable_http_client(self._url, http_client=transport) as (
                reader, writer, _
            ):
                async with ClientSession(reader, writer) as session:
                    async with asyncio.timeout(self._timeout):
                        await session.initialize()
                        result = await session.call_tool(tool, arguments)
        if result.isError:
            raise RuntimeError("MCP table lookup failed.")
        return result.structuredContent
