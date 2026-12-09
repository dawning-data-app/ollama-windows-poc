"""Read a named, approved CAS table using an asynchronous MCP session."""

import asyncio
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass

import anyio
import httpx
from mcp import ClientSession, McpError
from pandas import DataFrame

from viya_cron.windows_llm.table_probe import mcp_table_frame


@dataclass(frozen=True, eq=False)
class MCPTableReadResult:
    table_name: str
    rows: DataFrame


@dataclass(frozen=True)
class MCPTableExistsResult:
    table_name: str
    exists: bool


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

    async def read_table(self, *, table_name: str) -> MCPTableReadResult:
        payload = await self._call_table_tool("read_cas_table", table_name)
        try:
            frame = mcp_table_frame(payload.get("rows"), payload.get("columns"))
        except ValueError as error:
            raise MCPTableQueryError("MCP table lookup returned invalid columns or rows.") from error
        return MCPTableReadResult(table_name, frame)

    async def table_exists(self, *, table_name: str) -> MCPTableExistsResult:
        payload = await self._call_table_tool("cas_table_exists", table_name)
        exists = payload.get("exists")
        if not isinstance(exists, bool):
            raise MCPTableQueryError("MCP table existence must be a boolean.")
        return MCPTableExistsResult(table_name, exists)

    async def _call_table_tool(self, tool: str, table_name: str) -> dict[str, object]:
        try:
            async with self._open_session() as session:
                async with asyncio.timeout(self._timeout):
                    result = await session.call_tool(tool, {"table_name": table_name})
        # The MCP SDK can group transport exceptions when its task groups exit.
        except* (
            McpError, httpx.HTTPError, OSError, ValueError, RuntimeError,
            anyio.BrokenResourceError, anyio.ClosedResourceError, anyio.EndOfStream,
        ) as error:
            raise MCPTableQueryError("MCP table lookup failed.") from error

        if result.isError or not isinstance(result.structuredContent, dict):
            raise MCPTableQueryError("MCP table lookup returned no structured result.")

        payload = result.structuredContent
        if payload.get("table_name") != table_name:
            raise MCPTableQueryError("MCP table lookup returned an invalid source.")

        return payload
