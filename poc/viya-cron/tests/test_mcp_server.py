"""Verify CAS MCP server assembly, entry points, and the loopback contract."""

import asyncio
from contextlib import asynccontextmanager
from datetime import timedelta
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.types import CallToolResult, TextContent
from pandas import DataFrame, Timestamp
import uvicorn

from viya_cron.integration.config.models import Config
from viya_cron.integration.connection.factory import Factory
from viya_cron.windows_llm.presentation import mcp_server
from viya_cron.windows_llm.presentation.mcp_server import cli, create_server
from viya_cron.windows_llm.presentation.mcp_server.dependencies.config import MCPServerConfig
from viya_cron.windows_llm.presentation.mcp_server.dependencies.container import build_container


_READ_TOOL = "read_cas_table"
_EXISTS_TOOL = "cas_table_exists"
_TOKEN = "synthetic-test-token"
_BACKEND_DETAIL = "private backend detail"
_TABLE = "Mixed Case Table"
_REQUEST = {"table_name": _TABLE}


class _FetchResult(dict):
    severity = 0


class MCPServerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.sessions = []
        self.constructor = Mock(side_effect=self._new_session)
        self.read_error = False
        self.cleanup_error = False
        self.tables = {
            _TABLE: DataFrame([
                {"label": "Alpha", "start": Timestamp("2026-01-05T12:34:56.123456789"), "quantity": 5},
                {"label": "Other", "start": None, "quantity": 7},
            ]),
            "unregistered_events": DataFrame(columns=["title", "department"]),
        }
        config = Config.create({
            "VIYA_CAS_URL": "https://cas.example.invalid",
            "VIYA_CAS_AUTH": "password",
            "VIYA_CAS_USER": "synthetic-user",
            "CAS_CLIENT_SSL_CA_LIST": "security/pems/synthetic.pem",
        })
        provider = Factory(self.constructor, input_root=Path.cwd()).create(config, "synthetic-password")

        listener = self.enterContext(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        server = create_server(
            provider, caslib="approved", token=_TOKEN, port=port,
        )
        self.url = f"http://127.0.0.1:{port}/mcp"
        self.http_server = uvicorn.Server(uvicorn.Config(
            server.streamable_http_app(), access_log=False, log_level="error",
            timeout_graceful_shutdown=3,
        ))
        self.server_task = asyncio.create_task(self.http_server.serve(sockets=[listener]))
        self.addAsyncCleanup(self._stop_server)
        async with asyncio.timeout(5):
            while not self.http_server.started:
                if self.server_task.done():
                    self.server_task.result()
                    self.fail("The loopback server exited before becoming ready.")
                await asyncio.sleep(0.01)

    async def _stop_server(self) -> None:
        self.http_server.should_exit = True
        await asyncio.wait_for(self.server_task, 5)

    def _new_session(self, *args, **kwargs) -> Mock:
        session = Mock(spec=["retrieve", "close"])
        session.retrieve.side_effect = self._retrieve
        self.sessions.append(session)
        return session

    def _retrieve(self, action: str, **options: object) -> object:
        if action == "session.endsession":
            if self.cleanup_error:
                raise RuntimeError(_BACKEND_DETAIL)
            return SimpleNamespace(severity=0)
        if self.read_error:
            raise RuntimeError(_BACKEND_DETAIL)
        if action == "table.tableExists":
            self.assertEqual(set(options), {"name", "caslib"})
            self.assertEqual(options["caslib"], "approved")
            return _FetchResult(exists=2 if options["name"] in self.tables else 0)
        table = options["table"]
        self.assertEqual(set(table), {"name", "caslib"})
        self.assertEqual(table["caslib"], "approved")
        frame = self.tables[table["name"]]
        if action == "simple.numRows":
            return _FetchResult(numrows=0)
        if action == "table.columnInfo":
            return _FetchResult(ColumnInfo=DataFrame({"Column": frame.columns}))
        self.assertEqual(action, "table.fetch")
        self.assertNotIn("fetchvars", options)
        return _FetchResult() if frame.empty else _FetchResult(Fetch=frame)

    @asynccontextmanager
    async def _client(self):
        headers = {"Authorization": f"Bearer {_TOKEN}"}
        async with httpx.AsyncClient(headers=headers, timeout=5, trust_env=False) as transport:
            async with streamable_http_client(self.url, http_client=transport) as (reader, writer, _):
                async with ClientSession(reader, writer, read_timeout_seconds=timedelta(seconds=5)) as session:
                    await session.initialize()
                    yield session

    async def test_lists_only_the_two_named_read_only_tools(self) -> None:
        async with self._client() as client:
            tools = (await client.list_tools()).tools
            self.assertEqual([tool.name for tool in tools], [_READ_TOOL, _EXISTS_TOOL])
            for phrase in ("YYYY-MM-DD", "HH:MM:SS[.ffffff]", "YYYY-MM-DDTHH:MM:SS.fffffffff",
                           "null", "unknown meaning", "entire read"):
                self.assertIn(phrase, tools[0].description)
            for tool in tools:
                self.assertEqual(tool.inputSchema["required"], ["table_name"])
                self.assertEqual(tool.inputSchema["properties"]["table_name"]["type"], "string")
            for tool, fields in zip(tools, (
                {"table_name", "columns", "rows"}, {"table_name", "exists"},
            ), strict=True):
                self.assertEqual(set(tool.outputSchema["required"]), fields)
                self.assertEqual(set(tool.outputSchema["properties"]), fields)
        self.constructor.assert_not_called()

    async def test_read_preserves_the_raw_columns_rows_and_exact_table_name(self) -> None:
        async with self._client() as client:
            result = await client.call_tool(_READ_TOOL, _REQUEST)
        self._assert_tool_result(result, {
            "table_name": _TABLE, "columns": ["label", "start", "quantity"],
            "rows": [
                {"label": "Alpha", "start": "2026-01-05T12:34:56.123456789", "quantity": 5},
                {"label": "Other", "start": None, "quantity": 7},
            ],
        })
        self.constructor.assert_called_once()
        self.assertEqual([call.args[0] for call in self.sessions[0].retrieve.call_args_list], [
            "table.fetch", "session.endsession",
        ])
        self.sessions[0].close.assert_called_once_with()

    async def test_loopback_preserves_large_integer_and_rejects_infinity(self) -> None:
        exact = 9223372036854775806
        self.tables[_TABLE] = DataFrame({"id": [exact], "value": [1.2345678901234567]})
        async with self._client() as client:
            self._assert_tool_result(await client.call_tool(_READ_TOOL, _REQUEST), {
                "table_name": _TABLE, "columns": ["id", "value"],
                "rows": [{"id": exact, "value": 1.2345678901234567}],
            })
            self.tables[_TABLE]["value"] = [float("inf")]
            self._assert_tool_error(await client.call_tool(_READ_TOOL, _REQUEST))
        self.assertEqual([call.args[0] for call in self.sessions[-1].retrieve.call_args_list], [
            "table.fetch", "session.endsession",
        ])
        self.sessions[-1].close.assert_called_once_with()

    async def test_empty_named_table_keeps_its_observed_columns(self) -> None:
        async with self._client() as client:
            result = await client.call_tool(_READ_TOOL, {"table_name": "unregistered_events"})
        self._assert_tool_result(result, {
            "table_name": "unregistered_events",
            "columns": ["title", "department"], "rows": [],
        })
        self.assertEqual([call.args[0] for call in self.sessions[0].retrieve.call_args_list], [
            "table.fetch", "simple.numRows", "table.columnInfo", "session.endsession",
        ])
        self.sessions[0].close.assert_called_once_with()

    async def test_checks_existence_without_fetch_for_present_and_absent_tables(self) -> None:
        async with self._client() as client:
            for table, exists in ((_TABLE, True), ("unregistered_events", True), ("missing", False)):
                with self.subTest(table=table):
                    result = await client.call_tool(_EXISTS_TOOL, {"table_name": table})
                    self._assert_tool_result(result, {
                        "table_name": table, "exists": exists,
                    })
        self.assertEqual(len(self.sessions), 3)
        for session in self.sessions:
            self.assertEqual([call.args[0] for call in session.retrieve.call_args_list], [
                "table.tableExists", "session.endsession",
            ])
            session.close.assert_called_once_with()

    async def test_invalid_arguments_and_removed_tools_open_no_session(self) -> None:
        async with self._client() as client:
            for tool in (_READ_TOOL, _EXISTS_TOOL):
                for arguments in (
                    {}, {"table_name": 42}, {"table_name": " "},
                    dict(_REQUEST, caslib="other"), dict(_REQUEST, columns=["label"]),
                    dict(_REQUEST, where="ignored"),
                ):
                    with self.subTest(tool=tool, arguments=arguments):
                        self.assertTrue((await client.call_tool(tool, arguments)).isError)
            for tool, arguments in (
                ("search_cas_table", dict(_REQUEST, keyword="alpha")),
                ("read_arena_month", {"month": "2026-01"}),
                ("list_arena_months", {}),
            ):
                self.assertTrue((await client.call_tool(tool, arguments)).isError)
        self.constructor.assert_not_called()

    async def test_requires_bearer_authentication_before_opening_a_session(self) -> None:
        async with httpx.AsyncClient(timeout=5, trust_env=False) as client:
            for name, arguments in (
                (_READ_TOOL, _REQUEST), (_EXISTS_TOOL, _REQUEST),
            ):
                for headers in ({}, {"Authorization": "Bearer incorrect"}):
                    with self.subTest(name=name, headers=headers):
                        response = await client.post(
                            self.url,
                            json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                  "params": {"name": name, "arguments": arguments}},
                            headers={"Accept": "application/json, text/event-stream", **headers},
                        )
                        self.assertEqual(response.status_code, 401)
        self.constructor.assert_not_called()

    async def test_sanitizes_a_connection_error(self) -> None:
        self.constructor.side_effect = RuntimeError(_BACKEND_DETAIL)
        async with self._client() as client:
            self._assert_tool_error(await client.call_tool(_READ_TOOL, _REQUEST))
        self.assertEqual(self.sessions, [])

    async def test_sanitizes_read_and_cleanup_failures_and_attempts_close(self) -> None:
        async with self._client() as client:
            for self.read_error, self.cleanup_error in ((True, False), (False, True), (True, True)):
                with self.subTest(read=self.read_error, cleanup=self.cleanup_error):
                    self._assert_tool_error(await client.call_tool(_READ_TOOL, _REQUEST))
                    session = self.sessions[-1]
                    self.assertEqual(session.retrieve.call_args.args, ("session.endsession",))
                    session.close.assert_called_once_with()

    async def test_sanitizes_an_unsupported_value_and_cleans_up(self) -> None:
        self.tables[_TABLE]["private"] = [_BACKEND_DETAIL.encode(), b"other"]
        async with self._client() as client:
            self._assert_tool_error(await client.call_tool(_READ_TOOL, _REQUEST))
        session = self.sessions[-1]
        self.assertEqual(session.retrieve.call_args.args, ("session.endsession",))
        session.close.assert_called_once_with()

    def _assert_tool_result(self, result: CallToolResult, expected: dict[str, object]) -> None:
        self.assertFalse(result.isError)
        self.assertEqual(result.structuredContent, expected)
        self.assertEqual(len(result.content), 1)
        content = result.content[0]
        self.assertIsInstance(content, TextContent)
        self.assertEqual(json.loads(content.text), expected)

    def _assert_tool_error(self, result) -> None:
        self.assertTrue(result.isError)
        self.assertIsNone(result.structuredContent)
        self.assertIn("CAS table read failed.", result.content[0].text)
        self.assertNotIn(_BACKEND_DETAIL, result.model_dump_json())


class MCPServerCLITests(unittest.TestCase):
    def test_cli_passes_only_the_library_token_and_port(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "ca.pem").write_text("synthetic CA", encoding="utf-8")
            config = root / "cas.env"
            config.write_text(
                "VIYA_CAS_URL=https://cas.example.invalid\n"
                "VIYA_CAS_AUTH=password\n"
                "VIYA_CAS_USER=synthetic-user\n"
                "CAS_CLIENT_SSL_CA_LIST=ca.pem\n",
                encoding="utf-8",
            )
            args = [
                "--input-root", temp_dir, "--config", str(config), "--port", "8766",
                "--caslib", "approved",
            ]
            with (
                patch.object(cli, "_read_password", return_value="synthetic-password"),
                patch.object(cli, "create_server") as factory,
                patch.dict(os.environ, {"VIYA_CAS_MCP_TOKEN": _TOKEN}),
            ):
                mcp_server.main(args)
                self.assertEqual(factory.call_args.kwargs, {
                    "caslib": "approved", "token": _TOKEN, "port": 8766,
                })
                factory.return_value.run.assert_called_once_with(transport="streamable-http")

    def test_module_usage_lists_only_current_flags(self) -> None:
        project_root = Path(__file__).resolve().parents[1]
        env = os.environ | {"PYTHONPATH": str(project_root / "src")}
        command = [sys.executable, "-m", "viya_cron.windows_llm.presentation.mcp_server"]

        help_result = subprocess.run(
            [*command, "--help"], cwd=project_root, env=env, capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(help_result.returncode, 0, help_result.stderr)
        self.assertIn("usage: mcp_server.py ", help_result.stdout)
        self.assertIn("Read CAS tables from one configured library through a local MCP service.", help_result.stdout)
        for removed in ("--table-name", "--approved-table-name", "--search-column"):
            self.assertNotIn(removed, help_result.stdout)

        missing_args = subprocess.run(
            command, cwd=project_root, env=env, capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(missing_args.returncode, 2, missing_args.stderr)
        self.assertIn("usage: mcp_server.py ", missing_args.stderr)
        self.assertIn(
            "mcp_server.py: error: the following arguments are required: "
            "--input-root, --config, --port, --caslib",
            missing_args.stderr,
        )


class MCPServerConfigTests(unittest.TestCase):
    def test_keeps_exact_caslib_and_hides_token(self) -> None:
        config = MCPServerConfig(caslib="Mixed Case Library", token=_TOKEN, port=8766)
        self.assertEqual(config.caslib, "Mixed Case Library")
        self.assertNotIn(_TOKEN, repr(config))

    def test_rejects_invalid_port_library_and_token(self) -> None:
        settings = {"caslib": "approved", "token": _TOKEN, "port": 8766}
        for override, message in (
            ({"port": 0}, "Port must be between"),
            ({"caslib": " "}, "CAS library name must contain nonblank characters"),
            ({"token": "invalid token"}, "must contain a nonblank ASCII Bearer token"),
        ):
            with self.subTest(override=override), self.assertRaisesRegex(ValueError, message):
                MCPServerConfig(**(settings | override))


class MCPServerContainerTests(unittest.IsolatedAsyncioTestCase):
    async def test_builds_authentication_without_opening_a_session(self) -> None:
        config = MCPServerConfig(caslib="approved", token=_TOKEN, port=8766)
        provider = Mock()
        container = build_container(config, provider)

        self.assertIs(container.config, config)
        self.assertIs(container.provider, provider)
        provider.connect.assert_not_called()

        access_token = await container.token_verifier.verify_token(_TOKEN)
        self.assertIsNotNone(access_token)
        self.assertEqual(access_token.client_id, "viya-cron-mcp")
        self.assertEqual(access_token.scopes, ["viya-cas:read"])
        self.assertIsNone(await container.token_verifier.verify_token("wrong-token"))
        self.assertEqual(str(container.auth.issuer_url), "http://127.0.0.1:8766/")
        self.assertEqual(container.auth.required_scopes, access_token.scopes)
