"""Serve approved CAS tables through a local, read-only MCP service."""

import argparse
import asyncio
from collections.abc import AsyncIterator, Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from functools import partial
import getpass
from hmac import compare_digest
import json
import os
from pathlib import Path
import sys
from typing import TypedDict
import warnings

from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.settings import AuthSettings
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from pandas import DataFrame
from starlette.applications import Starlette
from swat import CAS

from viya_cron.integration.config.loader import Loader
from viya_cron.integration.config.models import Config
from viya_cron.integration.connection.factory import Factory
from viya_cron.integration.connection.protocols import ConnectionProvider
from viya_cron.integration.table.gateway import Gateway
from viya_cron.windows_llm.adapter import Adapter
from viya_cron.windows_llm.searcher import Searcher
from viya_cron.windows_llm.table_probe import CASTableProbe, RENTAL_COLUMNS

_HOST = "127.0.0.1"
_SCOPE = "viya-cas:read"
_SEARCH_TOOL = "search_cas_table"
_READ_TOOL = "read_cas_table"
_TOKEN_ENV = "VIYA_CAS_MCP_TOKEN"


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


class _BearerVerifier(TokenVerifier):
    def __init__(self, token: str) -> None:
        if not token or not token.isascii() or not token.isprintable() or any(char.isspace() for char in token):
            raise ValueError(f"{_TOKEN_ENV} must contain a nonblank ASCII Bearer token without whitespace.")
        self._token = token.encode("utf-8")

    async def verify_token(self, token: str) -> AccessToken | None:
        if compare_digest(self._token, token.encode("utf-8")):
            return AccessToken(token=token, client_id="viya-cron-mcp", scopes=[_SCOPE])
        return None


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
    if not 1 <= port <= 65535:
        raise ValueError("Port must be between 1 and 65535.")
    if not caslib.strip() or not table_name.strip() or any(not column.strip() for column in search_columns):
        raise ValueError("CAS library, table and search column names must contain nonblank characters.")
    if any(not name.strip() for name in approved_table_names):
        raise ValueError("Approved CAS table names must contain nonblank characters.")
    approved_tables = frozenset((table_name, *approved_table_names))
    searcher = Searcher(columns=search_columns)
    server = _CasMCP(
        "Viya Cron CAS lookup",
        host=_HOST,
        port=port,
        stateless_http=True,
        json_response=True,
        token_verifier=_BearerVerifier(token),
        auth=AuthSettings(
            issuer_url=f"http://{_HOST}:{port}",
            resource_server_url=None,
            required_scopes=[_SCOPE],
        ),
    )

    def search_in_cas(keyword: str, table_name: str) -> _SearchResult:
        with provider.connect() as session:
            probe = CASTableProbe(Adapter(Gateway(session)), searcher)
            result = probe.probe(caslib=caslib, table_name=table_name, keyword=keyword)
            columns = _column_names(result.matched_rows)
            rows = _records(result.matched_rows)
        return {
            "caslib": result.caslib,
            "table_name": result.table_name,
            "columns": columns,
            "matched_rows": rows,
        }

    def read_in_cas() -> _ReadResult:
        with provider.connect() as session:
            frame = Adapter(Gateway(session)).fetch(table_name, caslib=caslib)
            columns = [column for column in _column_names(frame) if column in RENTAL_COLUMNS]
            rows = _records(frame.loc[:, columns])
        return {"caslib": caslib, "table_name": table_name, "columns": columns, "rows": rows}

    @server.tool(name=_SEARCH_TOOL)
    async def search_cas_table(keyword: str, table_name: str) -> _SearchResult:
        """Find literal, case-insensitive keyword matches in the named approved CAS table."""
        if table_name not in approved_tables:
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


def _read_password() -> str:
    if not sys.stdin.isatty():
        raise ValueError("CAS password input requires an interactive terminal.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            return getpass.getpass("SAS Viya password: ")
    except (getpass.GetPassWarning, EOFError, OSError, KeyboardInterrupt):
        raise ValueError("Unable to read the CAS password without echo.") from None


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--input-root", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--caslib", required=True)
    parser.add_argument("--table-name", required=True, help="Approved table used for full reads.")
    parser.add_argument(
        "--approved-table-name", action="append", default=[],
        help="Additional approved search table. Repeat to approve multiple tables.",
    )
    parser.add_argument("--search-column", action="append", required=True)
    args = parser.parse_args(argv)
    if not args.input_root.is_absolute() or not args.config.is_absolute():
        parser.error("--input-root and --config must be absolute paths.")
    try:
        config = Config.create(Loader.load(args.config))
        with (args.input_root / config.ca_path).open("rb") as ca_file:
            if not ca_file.read(1):
                raise ValueError("Empty CA file.")
    except (OSError, ValueError):
        parser.error("CAS configuration or CA file is invalid or unreadable.")
    try:
        provider = Factory(CAS, input_root=args.input_root).create(config, _read_password())
        server = create_server(
            provider,
            caslib=args.caslib,
            table_name=args.table_name,
            search_columns=tuple(args.search_column),
            token=os.environ.get(_TOKEN_ENV, ""),
            port=args.port,
            approved_table_names=tuple(args.approved_table_name),
        )
    except ValueError as error:
        parser.error(str(error))

    server.run(transport="streamable-http")


if __name__ == "__main__":
    main()
