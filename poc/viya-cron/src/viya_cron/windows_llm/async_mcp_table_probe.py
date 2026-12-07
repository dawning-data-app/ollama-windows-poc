"""Read a named, approved CAS table using an asynchronous MCP session."""

import asyncio
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

import anyio
import httpx
from mcp import ClientSession, McpError
from pandas import DataFrame

from viya_cron.windows_llm.table_probe import CASTableProbeResult


class MCPTableQueryError(Exception):
    """The MCP lookup failed or did not provide valid source evidence."""


class AsyncMCPTableProbe:
    def __init__(
        self,
        *,
        open_session: Callable[[], AbstractAsyncContextManager[ClientSession]],
        timeout: float,
    ) -> None:
        self._open_session = open_session
        self._timeout = timeout

    async def probe(self, *, table_name: str, keyword: str) -> CASTableProbeResult:
        try:
            async with self._open_session() as session:
                async with asyncio.timeout(self._timeout):
                    result = await session.call_tool(
                        "search_cas_table", {"table_name": table_name, "keyword": keyword}
                    )
        # The MCP SDK can group transport exceptions when its task groups exit.
        except* (
            McpError, httpx.HTTPError, OSError, ValueError, RuntimeError,
            anyio.BrokenResourceError, anyio.ClosedResourceError, anyio.EndOfStream,
        ) as error:
            raise MCPTableQueryError("MCP table lookup failed.") from error

        if result.isError or not isinstance(result.structuredContent, dict):
            raise MCPTableQueryError("MCP table lookup returned no structured result.")

        payload = result.structuredContent
        caslib = payload.get("caslib")
        observed_table = payload.get("table_name")
        if (
            not isinstance(caslib, str) or not caslib.strip()
            or not isinstance(observed_table, str) or observed_table != table_name
        ):
            raise MCPTableQueryError("MCP table lookup returned an invalid source.")

        columns = payload.get("columns")
        rows = payload.get("matched_rows")
        if not isinstance(columns, list) or not all(isinstance(column, str) for column in columns):
            raise MCPTableQueryError("MCP column names must be a list of strings.")
        names = set(columns)
        if len(names) != len(columns) or not isinstance(rows, list) or any(
            not isinstance(row, dict) or row.keys() != names for row in rows
        ):
            raise MCPTableQueryError("MCP columns and matched row keys must agree.")

        return CASTableProbeResult(caslib, observed_table, DataFrame(rows, columns=columns, dtype=object))
