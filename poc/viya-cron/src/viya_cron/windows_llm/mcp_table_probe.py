"""Query an approved CAS table through the local read-only MCP service."""

import asyncio
import math
from urllib.parse import urlsplit

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from pandas import DataFrame

from viya_cron.windows_llm.table_probe import CASTableProbeResult, TableProbe


class MCPTableProbe(TableProbe):
    """Use the synchronous TableProbe interface with a loopback MCP endpoint."""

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
        if (caslib, table_name) != (self._caslib, self._table_name):
            raise ValueError("MCP lookup must use the approved CAS table.")
        response = asyncio.run(self._search(keyword))
        if not isinstance(response, dict) or (
            response.get("caslib"), response.get("table_name")
        ) != (caslib, table_name):
            raise ValueError("MCP response must identify the approved CAS table.")

        rows = response.get("matched_rows")
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise ValueError("MCP matched_rows must be a list of records.")
        if "columns" in response:
            columns = response["columns"]
        elif rows:
            columns = list(rows[0])
        else:
            columns = []
        if not isinstance(columns, list) or not all(isinstance(column, str) for column in columns):
            raise ValueError("MCP columns must be a list of strings.")
        column_names = set(columns)
        if len(column_names) != len(columns) or any(row.keys() != column_names for row in rows):
            raise ValueError("MCP columns and matched row keys must agree.")
        return CASTableProbeResult(
            caslib=caslib,
            table_name=table_name,
            matched_rows=DataFrame(rows, columns=columns, dtype=object),
        )

    async def _search(self, keyword: str) -> dict[str, object] | None:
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
                        result = await session.call_tool("search_cas_table", {"keyword": keyword})
        if result.isError:
            raise RuntimeError("MCP table lookup failed.")
        return result.structuredContent
