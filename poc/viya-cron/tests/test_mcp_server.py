"""Verify the single-table MCP contract through loopback Streamable HTTP."""

import asyncio
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
import socket
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from pandas import DataFrame, Timestamp
import uvicorn

from viya_cron.integration.config.models import Config
from viya_cron.integration.connection.factory import Factory
from viya_cron.windows_llm.presentation.mcp_server import create_server


_TOOL = "search_cas_table"
_READ_TOOL = "read_cas_table"
_TOKEN = "synthetic-test-token"
_BACKEND_DETAIL = "private backend detail"


class _FetchResult(dict):
    severity = 0


class MCPServerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.sessions = []
        self.constructor = Mock(side_effect=self._new_session)
        self.read_error = False
        self.cleanup_error = False
        self.full_table = None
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
            provider, caslib="approved", table_name="events",
            search_columns=("name",), token=_TOKEN, port=port,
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
        if self.full_table is not None and self.full_table.empty:
            if action == "simple.numRows":
                return _FetchResult(numrows=0)
            if action == "table.columnInfo":
                return _FetchResult(ColumnInfo=DataFrame({"Column": self.full_table.columns}))
            if action == "table.fetch":
                return _FetchResult()
        self.assertEqual(action, "table.fetch")
        self.assertEqual(options["table"], {"name": "events", "caslib": "approved"})
        if self.read_error:
            raise RuntimeError(_BACKEND_DETAIL)
        if self.full_table is not None:
            return _FetchResult(Fetch=self.full_table)
        return _FetchResult(Fetch=DataFrame([
            {"id": 4, "name": "Alpha", "start": Timestamp("2026-01-05T12:34:56.123456789"), "note": None},
            {"id": 2, "name": "Other", "start": None, "note": "alpha outside the searched column"},
            {"id": 1, "name": "ALPHA encore", "start": None, "note": "second match"},
        ]))

    @asynccontextmanager
    async def _client(self):
        headers = {"Authorization": f"Bearer {_TOKEN}"}
        async with httpx.AsyncClient(headers=headers, timeout=5, trust_env=False) as transport:
            async with streamable_http_client(self.url, http_client=transport) as (reader, writer, _):
                async with ClientSession(reader, writer, read_timeout_seconds=timedelta(seconds=5)) as session:
                    await session.initialize()
                    yield session

    async def test_lists_both_tools_and_preserves_keyword_response(self) -> None:
        async with self._client() as client:
            tools = (await client.list_tools()).tools
            self.assertEqual([tool.name for tool in tools], [_TOOL, _READ_TOOL])
            self.assertEqual(tools[0].inputSchema["required"], ["keyword"])
            self.assertEqual(tools[1].inputSchema["properties"], {})
            self.assertEqual(tools[0].inputSchema["properties"]["keyword"]["type"], "string")
            output_schema = tools[0].outputSchema
            self.assertIn("columns", output_schema["required"])
            columns_schema = output_schema["properties"]["columns"]
            self.assertEqual(columns_schema["type"], "array")
            self.assertEqual(columns_schema["items"]["type"], "string")

            matches = await client.call_tool(_TOOL, {"keyword": "alpha"})
            self.assertFalse(matches.isError)
            self.assertEqual(matches.structuredContent, {
                "caslib": "approved",
                "table_name": "events",
                "columns": ["id", "name", "start", "note"],
                "matched_rows": [
                    {"id": 4, "name": "Alpha", "start": "2026-01-05T12:34:56.123456789", "note": None},
                    {"id": 1, "name": "ALPHA encore", "start": None, "note": "second match"},
                ],
            })

            empty = await client.call_tool(_TOOL, {"keyword": "missing"})
            self.assertFalse(empty.isError)
            self.assertEqual(empty.structuredContent, {
                "caslib": "approved",
                "table_name": "events",
                "columns": ["id", "name", "start", "note"],
                "matched_rows": [],
            })

        self.assertEqual(self.constructor.call_count, 2)
        self.assertIsNot(self.sessions[0], self.sessions[1])
        for session in self.sessions:
            self.assertEqual([entry.args[0] for entry in session.retrieve.call_args_list], [
                "table.fetch", "session.endsession",
            ])
            session.close.assert_called_once_with()

    async def test_reads_every_row_and_only_observed_rental_columns(self) -> None:
        self.full_table = DataFrame([
            {"row_id": "july", "internal": "private", "event": "July event"},
            {"row_id": "august", "internal": "private", "event": "August event"},
        ])
        async with self._client() as client:
            result = await client.call_tool(_READ_TOOL)
        self.assertFalse(result.isError)
        self.assertEqual(result.structuredContent, {
            "caslib": "approved",
            "table_name": "events",
            "columns": ["row_id", "event"],
            "rows": [{"row_id": "july", "event": "July event"}, {"row_id": "august", "event": "August event"}],
        })
        self.constructor.assert_called_once()
        self.assertEqual([call.args[0] for call in self.sessions[0].retrieve.call_args_list], [
            "table.fetch", "session.endsession",
        ])
        self.sessions[0].close.assert_called_once_with()

    async def test_empty_full_table_keeps_its_observed_columns(self) -> None:
        self.full_table = DataFrame(columns=["event", "source_month"])
        async with self._client() as client:
            result = await client.call_tool(_READ_TOOL)
        self.assertFalse(result.isError)
        self.assertEqual(result.structuredContent, {
            "caslib": "approved", "table_name": "events", "columns": ["event", "source_month"], "rows": [],
        })
        self.constructor.assert_called_once()
        self.assertEqual([call.args[0] for call in self.sessions[0].retrieve.call_args_list], [
            "table.fetch", "simple.numRows", "table.columnInfo", "session.endsession",
        ])
        self.sessions[0].close.assert_called_once_with()

    async def test_rejects_invalid_arguments_before_opening_a_session(self) -> None:
        async with self._client() as client:
            for arguments in ({}, {"keyword": 123}, {"keyword": None}, {"keyword": " \t"}, {
                "keyword": "alpha", "table_name": "different",
            }):
                with self.subTest(arguments=arguments):
                    self.assertTrue((await client.call_tool(_TOOL, arguments)).isError)
            for arguments in ({"keyword": "alpha"}, {"table_name": "different"}, {"months": ["2026-07"]}):
                with self.subTest(arguments=arguments):
                    self.assertTrue((await client.call_tool(_READ_TOOL, arguments)).isError)
        self.constructor.assert_not_called()

    async def test_requires_bearer_authentication_before_opening_a_session(self) -> None:
        async with httpx.AsyncClient(timeout=5, trust_env=False) as client:
            for name, arguments in ((_TOOL, {"keyword": "alpha"}), (_READ_TOOL, {})):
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
            self._assert_tool_error(await client.call_tool(_TOOL, {"keyword": "alpha"}))
        self.assertEqual(self.sessions, [])

    async def test_sanitizes_read_and_cleanup_failures_and_attempts_close(self) -> None:
        async with self._client() as client:
            for self.read_error, self.cleanup_error in ((True, False), (False, True), (True, True)):
                with self.subTest(read=self.read_error, cleanup=self.cleanup_error):
                    self._assert_tool_error(await client.call_tool(_TOOL, {"keyword": "alpha"}))
                    session = self.sessions[-1]
                    self.assertEqual(session.retrieve.call_args.args, ("session.endsession",))
                    session.close.assert_called_once_with()

    async def test_sanitizes_a_serialization_failure_and_cleans_up(self) -> None:
        async with self._client() as client:
            with patch.object(DataFrame, "to_json", side_effect=ValueError(_BACKEND_DETAIL)):
                self._assert_tool_error(await client.call_tool(_TOOL, {"keyword": "alpha"}))
        session = self.sessions[-1]
        self.assertEqual(session.retrieve.call_args.args, ("session.endsession",))
        session.close.assert_called_once_with()

    def _assert_tool_error(self, result) -> None:
        self.assertTrue(result.isError)
        self.assertIsNone(result.structuredContent)
        self.assertIn("CAS table lookup failed.", result.content[0].text)
        self.assertNotIn(_BACKEND_DETAIL, result.model_dump_json())
