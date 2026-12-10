"""Read CAS tables from one configured library through a local MCP service."""

import asyncio
from collections.abc import AsyncIterator, Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from functools import partial
import logging
from typing import TypedDict

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from starlette.applications import Starlette
from swat import CAS

from viya_cron.integration.connection.protocols import ConnectionProvider
from viya_cron.integration.table.gateway import Gateway


from .dependencies.config import MCPServerConfig
from .dependencies.container import HOST, build_container
from .normalization.mappers.swat import SwatFetchMapper
from .normalization.normalizer import CanonicalRecordsNormalizer
from .normalization.pipeline import NormalizationPipeline
from .normalization.policy import CanonicalPolicy
from .normalization.primitives import JsonEncoder
from .normalization.types import NormalizationError

_READ_TOOL = "read_cas_table"
_EXISTS_TOOL = "cas_table_exists"
_LOGGER = logging.getLogger(__name__)


class _ReadResult(TypedDict):
    table_name: str
    columns: list[str]
    rows: list[dict[str, object]]


class _ExistsResult(TypedDict):
    table_name: str
    exists: bool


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
        if name in (_READ_TOOL, _EXISTS_TOOL):
            table_name = arguments.get("table_name")
            if arguments.keys() != {"table_name"} or not isinstance(table_name, str) or not table_name.strip():
                raise ToolError(f"{name} requires one nonblank table_name string.")
        return await super().call_tool(name, arguments)


def create_server(
    provider: ConnectionProvider[CAS],
    *,
    caslib: str,
    token: str,
    port: int,
) -> FastMCP:
    """Bind both operations to the configured CAS library."""
    config = MCPServerConfig(caslib=caslib, token=token, port=port)
    container = build_container(config, provider)
    pipeline = NormalizationPipeline(
        mapper=SwatFetchMapper(),
        normalizer=CanonicalRecordsNormalizer(),
        policy=CanonicalPolicy(),
        encoder=JsonEncoder(),
    )
    server = _CasMCP(
        "Viya Cron CAS lookup",
        host=HOST,
        port=config.port,
        stateless_http=True,
        json_response=True,
        token_verifier=container.token_verifier,
        auth=container.auth,
    )

    def read_in_cas(table_name: str) -> _ReadResult:
        with container.provider.connect() as session:
            fetched = Gateway(session).read_fetch(table_name, caslib=config.caslib)
            records = pipeline.normalize(fetched)
        return {"table_name": table_name, "columns": records.columns, "rows": records.rows}

    def exists_in_cas(table_name: str) -> _ExistsResult:
        with container.provider.connect() as session:
            exists = Gateway(session).exists(table_name, caslib=config.caslib)
        return {"table_name": table_name, "exists": exists}

    @server.tool(name=_READ_TOOL)
    async def read_cas_table(table_name: str) -> _ReadResult:
        """Read every row and available column from the named table in the configured library.

        Values retain their JSON scalar types. Verified missing values are null.
        Dates use YYYY-MM-DD, times use HH:MM:SS[.ffffff], and datetimes use
        YYYY-MM-DDTHH:MM:SS.fffffffff. Datetimes preserve their offset, use Z for
        UTC, and omit the suffix when naive. Times preserve any known offset.
        Only verified date encodings are decoded. Values of unknown meaning
        retain their JSON representation. An invalid or unsupported value,
        including Infinity, fails the entire read.
        """
        try:
            return await server.run_cas(partial(read_in_cas, table_name))
        except NormalizationError as error:
            _LOGGER.warning("CAS table normalization failed: %s", error)
            raise ToolError("CAS table read failed.") from None
        except Exception:
            raise ToolError("CAS table read failed.") from None

    @server.tool(name=_EXISTS_TOOL)
    async def cas_table_exists(table_name: str) -> _ExistsResult:
        """Check whether the named table exists in the configured library."""
        try:
            return await server.run_cas(partial(exists_in_cas, table_name))
        except Exception:
            raise ToolError("CAS table existence check failed.") from None

    return server
