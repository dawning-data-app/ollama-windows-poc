"""Read a named, approved CAS table using an asynchronous MCP session."""

import asyncio
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

import anyio
import httpx
from mcp import ClientSession, McpError

from viya_cron.windows_llm.table_probe import CASTableReadResult, mcp_table_frame


class MCPTableQueryError(Exception):
    """The MCP lookup failed or did not provide valid source evidence."""


class AsyncMCPTableProbe:
    def __init__(
        self,
        *,
        open_session: Callable[[], AbstractAsyncContextManager[ClientSession]],
        timeout: float,
        caslib: str | None = None,
    ) -> None:
        self._open_session = open_session
        self._timeout = timeout
        self._caslib = caslib

    async def read_table(self, *, table_name: str) -> CASTableReadResult:
        caslib = self._caslib
        if not isinstance(caslib, str) or not caslib.strip():
            raise MCPTableQueryError("MCP lookup requires a configured CAS library.")

        try:
            async with self._open_session() as session:
                async with asyncio.timeout(self._timeout):
                    result = await session.call_tool(
                        "read_cas_table", {"table_name": table_name}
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
        if payload.get("table_name") != table_name:
            raise MCPTableQueryError("MCP table lookup returned an invalid source.")

        try:
            frame = mcp_table_frame(payload.get("rows"), payload.get("columns"))
        except ValueError as error:
            raise MCPTableQueryError("MCP table lookup returned invalid columns or rows.") from error
        return CASTableReadResult(caslib, table_name, frame)
