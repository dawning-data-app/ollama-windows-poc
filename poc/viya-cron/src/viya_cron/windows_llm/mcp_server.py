"""Serve one approved CAS table as a local, read-only MCP tool."""

import argparse
import asyncio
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
from swat import CAS

from viya_cron.integration.config.loader import Loader
from viya_cron.integration.config.models import Config
from viya_cron.integration.connection.factory import Factory
from viya_cron.integration.connection.protocols import ConnectionProvider
from viya_cron.integration.table.gateway import Gateway
from viya_cron.windows_llm.adapter import Adapter
from viya_cron.windows_llm.searcher import Searcher
from viya_cron.windows_llm.table_probe import CASTableProbe

_HOST = "127.0.0.1"
_SCOPE = "viya-cas:read"
_TOOL_NAME = "search_cas_table"
_TOKEN_ENV = "VIYA_CAS_MCP_TOKEN"


class _SearchResult(TypedDict):
    caslib: str
    table_name: str
    columns: list[str]
    matched_rows: list[dict[str, object]]


class _CasMCP(FastMCP):
    async def call_tool(self, name: str, arguments: dict[str, object]):
        # Check raw arguments before FastMCP can coerce or discard fields.
        if name == _TOOL_NAME:
            keyword = arguments.get("keyword")
            if arguments.keys() != {"keyword"} or not isinstance(keyword, str) or not keyword.strip():
                raise ToolError("search_cas_table requires one nonblank string argument: keyword.")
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
) -> FastMCP:
    """Bind the tool to a single table and the caller's on-demand CAS provider."""
    if not 1 <= port <= 65535:
        raise ValueError("Port must be between 1 and 65535.")
    if not caslib.strip() or not table_name.strip() or any(not column.strip() for column in search_columns):
        raise ValueError("CAS library, table and search column names must contain nonblank characters.")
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

    def search_in_cas(keyword: str) -> _SearchResult:
        with provider.connect() as session:
            probe = CASTableProbe(Adapter(Gateway(session)), searcher)
            result = probe.probe(caslib=caslib, table_name=table_name, keyword=keyword)
            column_index = result.matched_rows.columns
            columns = column_index.tolist()
            if not column_index.is_unique or not all(isinstance(column, str) for column in columns):
                raise ValueError("CAS column names must be unique strings.")
            rows = json.loads(
                result.matched_rows.to_json(
                    orient="records", date_format="iso", date_unit="ns", double_precision=15,
                )
            )
        return {
            "caslib": result.caslib,
            "table_name": result.table_name,
            "columns": columns,
            "matched_rows": rows,
        }

    @server.tool(name=_TOOL_NAME)
    async def search_cas_table(keyword: str) -> _SearchResult:
        """Find literal, case-insensitive keyword matches in the configured CAS table."""
        try:
            return await asyncio.to_thread(search_in_cas, keyword)
        except Exception:
            raise ToolError("CAS table lookup failed.") from None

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
    parser.add_argument("--table-name", required=True)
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
        )
    except ValueError as error:
        parser.error(str(error))

    server.run(transport="streamable-http")


if __name__ == "__main__":
    main()
