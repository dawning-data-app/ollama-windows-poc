"""Opt-in Q1 acceptance on the Windows host running MCP and OpenCode.

From this project in Windows PowerShell, set PYTHONPATH=src and
VIYA_Q1_WINDOWS_E2E=1. Supply VIYA_Q1_E2E_MCP_URL, VIYA_CAS_MCP_TOKEN,
VIYA_Q1_E2E_OPENCODE_BASE_URL, and VIYA_Q1_E2E_OPENCODE_MODEL for the
running services. Then run:

    uv run --locked python -m unittest discover -s tests -p test_q1_windows_e2e.py -k q1_windows_e2e -v
"""

import asyncio
import os
import secrets
import socket
import sys
import unittest
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import date
from unittest.mock import patch

import httpx
import uvicorn
from mcp import ClientSession, McpError
from mcp.types import Tool

from viya_cron.windows_llm.answer_pipeline import AnswerStatus, RentalAnswer, TableAnswerSource
from viya_cron.windows_llm.opencode_agent.client import OpenCodeClient
from viya_cron.windows_llm.opencode_agent.schema import AgentResponseSchema
from viya_cron.windows_llm.presentation.http_api import MCPClientConfig, OpenCodeClientConfig, create_app
from viya_cron.windows_llm.presentation.http_api.dependencies import providers
from viya_cron.windows_llm.question_processor import QuestionAnswer, QuestionProcessor
from viya_cron.windows_llm.table_probe import arena_month_frame, mcp_table_frame, normalize_arena_date


_TABLE = "TAIPEI_ARENA_202601_V2"
_EVENT = "2026Energy演唱會"
_MONTH_START = date(2026, 1, 1)
_MONTH_END = date(2026, 1, 31)
_EXPECTED_ANSWER = RentalAnswer("用心音樂國際有限公司", "娛樂", "2026-01-05", "2026-01-11")
_COLUMNS = {"event", "vendor", "event_type", "rental_start", "rental_end", "row_id"}


@dataclass
class _Observation:
    tools: list[Tool] = field(default_factory=list)
    list_error: str | None = None
    tool_calls: list[tuple[str, dict | None]] = field(default_factory=list)
    table_payload: object = None
    decision: QuestionAnswer | None = None
    open_code_calls: list[tuple[str, str]] = field(default_factory=list)
    session_id: str | None = None
    message_format: object = None
    structured: object = None
    delete_confirmation: object = None


@unittest.skipUnless(sys.platform == "win32", "live Q1 acceptance requires the Windows service host")
@unittest.skipUnless(os.environ.get("VIYA_Q1_WINDOWS_E2E") == "1", "set VIYA_Q1_WINDOWS_E2E=1 to opt in")
class Q1WindowsE2ETests(unittest.IsolatedAsyncioTestCase):
    async def test_q1_windows_e2e(self) -> None:
        mcp_config, open_code_config = self._service_configs()
        observation = _Observation()
        self._observe_request(observation)

        token = secrets.token_urlsafe()
        app = create_app(
            api_token=token,
            mcp_client_config=mcp_config,
            opencode_client_config=open_code_config,
        )
        origin = await self._start_loopback(app)
        request_timeout = 3 * mcp_config.timeout + 2 * open_code_config.timeout + 15
        async with httpx.AsyncClient(
            base_url=origin, trust_env=False, timeout=request_timeout,
        ) as client:
            response = await client.post(
                "/v1/answers",
                headers={"Authorization": f"Bearer {token}"},
                json={"question_id": "Q1"},
            )

        # Keep the checks independent so a failed HTTP response still gives
        # evidence of which part of the real request could not be confirmed.
        with self.subTest(stage="MCP schema and CAS source"):
            self._check_source(observation)
        with self.subTest(stage="OpenCode structured reply and session deletion"):
            self._check_open_code(observation)
        with self.subTest(stage="HTTP answer"):
            self._check_http(response, observation)

    def _service_configs(self) -> tuple[MCPClientConfig, OpenCodeClientConfig]:
        names = (
            "VIYA_Q1_E2E_MCP_URL",
            "VIYA_CAS_MCP_TOKEN",
            "VIYA_Q1_E2E_OPENCODE_BASE_URL",
            "VIYA_Q1_E2E_OPENCODE_MODEL",
        )
        missing = [name for name in names if not os.environ.get(name)]
        self.assertFalse(missing, f"Missing live service settings: {', '.join(missing)}")
        mcp_url, mcp_token, open_code_url, model = (os.environ[name] for name in names)
        return (
            MCPClientConfig(url=mcp_url, token=mcp_token),
            OpenCodeClientConfig(base_url=open_code_url, model=model),
        )

    def _observe_request(self, observation: _Observation) -> None:
        open_mcp_session = providers.open_mcp_session
        call_tool = ClientSession.call_tool
        run_question = QuestionProcessor.run
        request_json = OpenCodeClient._request_json

        @asynccontextmanager
        async def observe_mcp_session(config):
            async with open_mcp_session(config) as session:
                # Fetch metadata before the probe's read timeout starts.
                try:
                    async with asyncio.timeout(config.timeout):
                        observation.tools = (await session.list_tools()).tools
                except (TimeoutError, McpError, httpx.HTTPError) as error:
                    observation.list_error = type(error).__name__
                yield session

        async def observe_tool(session, name, arguments=None, **kwargs):
            observation.tool_calls.append((name, arguments))
            result = await call_tool(session, name, arguments, **kwargs)
            if name == "read_cas_table" and not result.isError:
                observation.table_payload = result.structuredContent
            return result

        async def observe_decision(processor, question_id):
            answer = await run_question(processor, question_id)
            observation.decision = answer
            return answer

        async def observe_open_code(client, method, path, **kwargs):
            observation.open_code_calls.append((method, path))
            if method == "POST" and path.endswith("/message"):
                observation.message_format = kwargs["json"].get("format")
            result = await request_json(client, method, path, **kwargs)
            if method == "POST" and path == "/session" and isinstance(result, dict):
                observation.session_id = result.get("id")
            elif method == "POST" and path.endswith("/message") and isinstance(result, dict):
                info = result.get("info")
                if isinstance(info, dict):
                    observation.structured = info.get("structured")
            elif method == "DELETE":
                observation.delete_confirmation = result
            return result

        self.enterContext(patch.object(providers, "open_mcp_session", new=observe_mcp_session))
        self.enterContext(patch.object(ClientSession, "call_tool", new=observe_tool))
        self.enterContext(patch.object(QuestionProcessor, "run", new=observe_decision))
        self.enterContext(patch.object(OpenCodeClient, "_request_json", new=observe_open_code))

    async def _start_loopback(self, app) -> str:
        listener = self.enterContext(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
        listener.bind(("127.0.0.1", 0))
        host, port = listener.getsockname()
        server = uvicorn.Server(uvicorn.Config(
            app, access_log=False, log_level="critical", timeout_graceful_shutdown=3,
        ))
        task = asyncio.create_task(server.serve(sockets=[listener]))
        self.addAsyncCleanup(self._stop_server, server, task)
        async with asyncio.timeout(5):
            while not server.started:
                if task.done():
                    task.result()
                    self.fail("Uvicorn exited before the test app was ready.")
                await asyncio.sleep(0.01)
        return f"http://{host}:{port}"

    async def _stop_server(self, server, task) -> None:
        server.should_exit = True
        await asyncio.wait_for(task, timeout=5)

    def _check_source(self, observation: _Observation) -> None:
        self.assertIsNone(observation.list_error, "MCP tools/list failed")
        tools = [tool for tool in observation.tools if tool.name == "read_cas_table"]
        self.assertEqual(len(tools), 1, "MCP must advertise one read_cas_table tool")
        tool = tools[0]
        self.assertEqual(tool.inputSchema["required"], ["table_name"])
        self.assertEqual(set(tool.inputSchema["properties"]), {"table_name"})
        self.assertEqual(tool.inputSchema["properties"]["table_name"]["type"], "string")
        self.assertIsNotNone(tool.outputSchema)
        fields = {"table_name": "string", "columns": "array", "rows": "array"}
        self.assertEqual(set(tool.outputSchema["required"]), fields.keys())
        self.assertEqual(
            {name: spec["type"] for name, spec in tool.outputSchema["properties"].items()},
            fields,
        )
        self.assertEqual(observation.tool_calls, [("read_cas_table", {"table_name": _TABLE})])

        payload = observation.table_payload
        self.assertIsInstance(payload, dict, "MCP could not read or return the CAS table")
        self.assertEqual(set(payload), fields.keys())
        self.assertEqual(payload["table_name"], _TABLE)
        frame = mcp_table_frame(payload["rows"], payload["columns"])
        arena_columns = not _COLUMNS.issubset(frame.columns)
        if arena_columns:
            frame = arena_month_frame(frame, "2026-01")
        matched_rows = []
        for row in frame.to_dict(orient="records"):
            if row["event"] != _EVENT:
                continue
            if arena_columns:
                row["rental_start"] = normalize_arena_date(row["rental_start"])
                row["rental_end"] = normalize_arena_date(row["rental_end"])
            start = self._parse_date(row["rental_start"], "rental_start")
            end = self._parse_date(row["rental_end"], "rental_end")
            self.assertLessEqual(start, end, "The CAS rental range is reversed")
            if start <= _MONTH_END and end >= _MONTH_START:
                matched_rows.append(row)
        self.assertEqual(len(matched_rows), 1, "Q1 must match exactly one CAS row in January")
        row = matched_rows[0]
        self.assertEqual(
            RentalAnswer(row["vendor"], row["event_type"], row["rental_start"], row["rental_end"]),
            _EXPECTED_ANSWER,
        )
        row_id = row["row_id"]
        self.assertTrue(isinstance(row_id, str) and row_id.strip(), "Q1 row_id must be nonblank text")
        self.assertIsNotNone(observation.decision, "The formal Q1 decision did not return")
        decision = observation.decision.result
        self.assertEqual(decision.status, AnswerStatus.ANSWERED)
        self.assertEqual(decision.answer, _EXPECTED_ANSWER)
        self.assertTrue(
            decision.source == TableAnswerSource(_TABLE, row_id),
            "Q1 must carry the table and the matched row ID from this request",
        )

    def _parse_date(self, value: object, field_name: str) -> date:
        message = f"CAS {field_name} must arrive as YYYY-MM-DD text"
        self.assertIsInstance(value, str, message)
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            self.fail(message)
        self.assertTrue(parsed.isoformat() == value, message)
        return parsed

    def _check_open_code(self, observation: _Observation) -> None:
        session_id = observation.session_id
        self.assertTrue(isinstance(session_id, str) and session_id, "OpenCode did not open a session")
        session_path = f"/session/{session_id}"
        self.assertTrue(
            observation.open_code_calls == [
                ("POST", "/session"), ("POST", f"{session_path}/message"), ("DELETE", session_path),
            ],
            "Expected one OpenCode session, one message, and deletion of that session",
        )
        self.assertIs(observation.delete_confirmation, True, "OpenCode did not confirm session deletion")
        self.assertEqual(observation.message_format, {
            "type": "json_schema", "schema": AgentResponseSchema.model_json_schema(),
        })
        self.assertIsInstance(observation.structured, dict, "OpenCode returned no structured answer")
        self.assertEqual(observation.structured.get("state"), "answered")
        answer = observation.structured.get("answer")
        self.assertTrue(isinstance(answer, str) and answer.strip(), "OpenCode returned a blank or null answer")

    def _check_http(self, response: httpx.Response, observation: _Observation) -> None:
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(set(result), {"question_id", "answer_state", "conclusion"})
        self.assertEqual(result["question_id"], "Q1")
        self.assertEqual(result["answer_state"], "Answered")
        conclusion = result["conclusion"]
        self.assertIsInstance(conclusion, str)
        self.assertIsInstance(observation.structured, dict)
        agent_answer = observation.structured.get("answer")
        self.assertIsInstance(agent_answer, str)
        self.assertEqual(conclusion, agent_answer.strip())
        self.assertIn(_EXPECTED_ANSWER.vendor, conclusion)
        self.assertIn(_EXPECTED_ANSWER.event_type, conclusion)
        self.assertRegex(conclusion, r"(?<!\d)2026[-/年]0?1[-/月]0?5(?!\d)")
        self.assertRegex(conclusion, r"(?<![\d/年-])(?:2026[-/年])?0?1[-/月]11(?!\d)")
