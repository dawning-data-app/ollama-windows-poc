"""Serve approved CAS tables through a local, read-only MCP service."""

import asyncio
from collections.abc import AsyncIterator, Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from functools import partial
import json
from typing import TypedDict

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from pandas import DataFrame
from starlette.applications import Starlette
from swat import CAS

from viya_cron.integration.connection.protocols import ConnectionProvider
from viya_cron.integration.table.gateway import Gateway
from viya_cron.windows_llm.adapter import Adapter
from viya_cron.windows_llm.table_probe import CASTableProbe, RENTAL_COLUMNS

from .dependencies.config import MCPServerConfig
from .dependencies.container import HOST, build_container

_SEARCH_TOOL = "search_cas_table"
_READ_TOOL = "read_cas_table"


class _SearchResult(TypedDict):
    caslib: str
    table_name: str
    columns: list[str]
    matched_rows: list[dict[str, object]]


class _ReadResult(TypedDict):
    caslib: str
    table_name: str
    columns: list[str]
    rows: list[dict[str, object]]


def _column_names(frame: DataFrame) -> list[str]:
    columns = frame.columns.tolist()
    if not frame.columns.is_unique or not all(isinstance(column, str) for column in columns):
        raise ValueError("CAS column names must be unique strings.")
    return columns


def _records(frame: DataFrame) -> list[dict[str, object]]:
    # Pandas omits records for a frame with no columns.
    if not len(frame.columns):
        return [{} for _ in frame.index]
    return json.loads(
        frame.to_json(orient="records", date_format="iso", date_unit="ns", double_precision=15)
    )


class _CasMCP(FastMCP):
    _cas_executor: ThreadPoolExecutor | None = None

    def streamable_http_app(self) -> Starlette:
        app = super().streamable_http_app()
        mcp_lifespan = app.router.lifespan_context

        @asynccontextmanager
        async def lifespan(app: Starlette) -> AsyncIterator[None]:
            # The transport lifespan is shared by all stateless MCP requests.
            executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="viya-cas")
            self._cas_executor = executor
            try:
                async with mcp_lifespan(app):
                    yield
            finally:
                self._cas_executor = None
                await asyncio.to_thread(executor.shutdown, cancel_futures=True)

        app.router.lifespan_context = lifespan
        return app

    async def run_cas[T](self, operation: Callable[[], T]) -> T:
        executor = self._cas_executor
        if executor is None:
            raise RuntimeError("CAS executor requires the HTTP app lifespan.")
        return await asyncio.get_running_loop().run_in_executor(executor, operation)

    async def call_tool(self, name: str, arguments: dict[str, object]):
        # Check raw arguments before FastMCP can coerce or discard fields.
        if name == _SEARCH_TOOL:
            if arguments.keys() != {"keyword", "table_name"} or any(
                not isinstance(value, str) or not value.strip() for value in arguments.values()
            ):
                raise ToolError("search_cas_table requires nonblank strings for keyword and table_name.")
        if name == _READ_TOOL and arguments:
            raise ToolError("read_cas_table does not accept arguments.")
        return await super().call_tool(name, arguments)


def create_server(
    provider: ConnectionProvider[CAS],
    *,
    caslib: str,
    table_name: str,
    search_columns: tuple[str, ...],
    token: str,
    port: int,
    approved_table_names: tuple[str, ...] = (),
) -> FastMCP:
    """Search approved tables and bind full reads to the configured table."""
    config = MCPServerConfig(
        caslib=caslib,
        table_name=table_name,
        search_columns=search_columns,
        token=token,
        port=port,
        approved_table_names=approved_table_names,
    )
    container = build_container(config, provider)
    server = _CasMCP(
        "Viya Cron CAS lookup",
        host=HOST,
        port=config.port,
        stateless_http=True,
        json_response=True,
        token_verifier=container.token_verifier,
        auth=container.auth,
    )

    def search_in_cas(keyword: str, table_name: str) -> _SearchResult:
        with container.provider.connect() as session:
            probe = CASTableProbe(Adapter(Gateway(session)), container.searcher)
            result = probe.probe(caslib=config.caslib, table_name=table_name, keyword=keyword)
            columns = _column_names(result.matched_rows)
            rows = _records(result.matched_rows)
        return {
            "caslib": result.caslib,
            "table_name": result.table_name,
            "columns": columns,
            "matched_rows": rows,
        }

    def read_in_cas() -> _ReadResult:
        with container.provider.connect() as session:
            frame = Adapter(Gateway(session)).fetch(config.table_name, caslib=config.caslib)
            columns = [column for column in _column_names(frame) if column in RENTAL_COLUMNS]
            rows = _records(frame.loc[:, columns])
        return {
            "caslib": config.caslib,
            "table_name": config.table_name,
            "columns": columns,
            "rows": rows,
        }

    @server.tool(name=_SEARCH_TOOL)
    async def search_cas_table(keyword: str, table_name: str) -> _SearchResult:
        """Find literal, case-insensitive keyword matches in the named approved CAS table."""
        if table_name not in config.approved_tables:
            raise ToolError("CAS table is not approved for search.")
        try:
            return await server.run_cas(partial(search_in_cas, keyword, table_name))
        except Exception:
            raise ToolError("CAS table lookup failed.") from None

    @server.tool(name=_READ_TOOL)
    async def read_cas_table() -> _ReadResult:
        """Read all rows and available rental columns from the configured CAS table."""
        try:
            return await server.run_cas(read_in_cas)
        except Exception:
            raise ToolError("CAS table read failed.") from None

    return server
