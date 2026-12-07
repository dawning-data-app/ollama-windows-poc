"""Verify the Viya caller against the Windows LLM API and transport failures."""

import asyncio
import socket
import unittest
from collections.abc import Callable
from contextlib import nullcontext
from unittest.mock import Mock

import httpx
import uvicorn
from fastapi import Request
from pandas import DataFrame
from swat.cas.results import CASResults

from viya_cron.integration.connection.protocols import ConnectionProvider
from viya_cron.viya_job.config import WindowsLLMClientConfig
from viya_cron.viya_job.windows_llm_client import (
    AnswerState,
    WindowsLLMAnswer,
    WindowsLLMClient,
    WindowsLLMClientError,
)
from viya_cron.windows_llm.agent import Agent
from viya_cron.windows_llm.answer_pipeline import AnswerSource
from viya_cron.windows_llm.presentation.http_api import (
    MCPClientConfig,
    OpenCodeClientConfig,
    create_app,
)
from viya_cron.windows_llm.presentation.http_api.dependencies import get_opencode_agent
from viya_cron.windows_llm.presentation.mcp_server import create_server


_TOKEN = "synthetic-windows-api-token"
_CONCLUSION = " 這是一則本機驗證的繁體中文結論。 "
_ORIGIN = "http://127.0.0.1:8765"
_ANSWER = {"question_id": "Q1", "conclusion": _CONCLUSION, "answer_state": "Answered"}


class WindowsLLMClientConfigTests(unittest.TestCase):
    def test_valid_config_uses_a_default_timeout_and_hides_the_token(self) -> None:
        config = WindowsLLMClientConfig("https://api.example.test/", _TOKEN)

        self.assertEqual(config.timeout, 30.0)
        self.assertNotIn(_TOKEN, repr(config))

    def test_invalid_config_is_rejected(self) -> None:
        for origin in (
            "/relative",
            "ftp://localhost",
            "http://",
            "http://localhost:bad",
            "http://localhost:70000",
            "http://localhost:0",
            "http://user:secret@localhost",
            "http://localhost/proxy",
            "http://localhost/?",
            "http://localhost/?q=1",
            "http://localhost/#",
            "http://local host",
        ):
            with self.subTest(origin=origin), self.assertRaisesRegex(ValueError, "base_url"):
                WindowsLLMClientConfig(origin, _TOKEN)
        for token in ("", "bad token", "bad\r\ntoken", "密碼"):
            with self.subTest(token=token), self.assertRaisesRegex(ValueError, "Bearer token"):
                WindowsLLMClientConfig(_ORIGIN, token)
        for timeout in (0.0, -1.0, float("nan"), float("inf")):
            with self.subTest(timeout=timeout), self.assertRaisesRegex(ValueError, "timeout"):
                WindowsLLMClientConfig(_ORIGIN, _TOKEN, timeout=timeout)


class WindowsLLMClientTransportTests(unittest.TestCase):
    def make_client(self, handler: Callable[[httpx.Request], httpx.Response]) -> WindowsLLMClient:
        transport = httpx.MockTransport(handler)
        self.http_client = self.enterContext(httpx.Client(
            transport=transport, timeout=99, follow_redirects=True, trust_env=False,
        ))
        config = WindowsLLMClientConfig(_ORIGIN, _TOKEN, timeout=2.5)
        return WindowsLLMClient(config, http_client=self.http_client)

    def test_injected_http_client_stays_open_and_uses_the_config_timeout(self) -> None:
        def respond(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.extensions["timeout"], httpx.Timeout(2.5).as_dict())
            return httpx.Response(200, json=_ANSWER)

        transport_handler = Mock(side_effect=respond)
        client = self.make_client(transport_handler)

        self.assertEqual(client.answer("Q1"), WindowsLLMAnswer("Q1", _CONCLUSION, AnswerState.ANSWERED))
        self.assertEqual(client.answer("Q1"), WindowsLLMAnswer("Q1", _CONCLUSION, AnswerState.ANSWERED))
        self.assertEqual(transport_handler.call_count, 2)
        self.assertFalse(self.http_client.is_closed)

    def test_redirect_is_reported_and_is_not_followed(self) -> None:
        handler = Mock(return_value=httpx.Response(
            307, headers={"Location": "https://other.example.test/"}, text="private response",
        ))
        client = self.make_client(handler)

        with self.assertRaisesRegex(WindowsLLMClientError, "HTTP 307") as error:
            client.answer("Q1")

        self.assertEqual(error.exception.status_code, 307)
        self.assertNotIn("private response", str(error.exception))
        handler.assert_called_once()

    def test_transport_failures_are_reported_without_retrying(self) -> None:
        for failure, message in (
            (httpx.ReadTimeout(_TOKEN), "timed out"),
            (httpx.ConnectError(_TOKEN), "request failed"),
        ):
            with self.subTest(error=type(failure).__name__):
                handler = Mock(side_effect=failure)
                client = self.make_client(handler)

                with self.assertRaisesRegex(WindowsLLMClientError, message) as error:
                    client.answer("Q1")

                self.assertIsNone(error.exception.status_code)
                self.assertNotIn(_TOKEN, str(error.exception))
                handler.assert_called_once()

    def test_invalid_success_responses_are_reported(self) -> None:
        for response in (
            httpx.Response(200, content=b"invalid json"),
            httpx.Response(200, json=[]),
            httpx.Response(200, json={**_ANSWER, "question_id": "Q2"}),
            httpx.Response(200, json={**_ANSWER, "conclusion": " "}),
            httpx.Response(200, json={"question_id": "Q1", "answer_state": "Answered"}),
        ):
            with self.subTest(response=response.content):
                client = self.make_client(lambda _: response)

                with self.assertRaisesRegex(WindowsLLMClientError, "invalid answer"):
                    client.answer("Q1")

    def test_parses_each_answer_state(self) -> None:
        for raw_state, expected_state in (
            ("Answered", AnswerState.ANSWERED),
            ("NoMatch", AnswerState.NO_MATCH),
            ("Indeterminate", AnswerState.INDETERMINATE),
            ("Failed", AnswerState.FAILED),
        ):
            with self.subTest(answer_state=raw_state):
                response = httpx.Response(200, json={**_ANSWER, "answer_state": raw_state})
                client = self.make_client(lambda _: response)

                self.assertIs(client.answer("Q1").answer_state, expected_state)

    def test_rejects_missing_or_invalid_answer_state(self) -> None:
        for state_fields in (
            {},
            {"answer_state": None},
            {"answer_state": "Unknown"},
            {"answer_state": "answered"},
            {"answer_state": 1},
        ):
            with self.subTest(state_fields=state_fields):
                response = httpx.Response(
                    200, json={"question_id": "Q1", "conclusion": _CONCLUSION, **state_fields},
                )
                client = self.make_client(lambda _: response)

                with self.assertRaisesRegex(WindowsLLMClientError, "invalid answer") as error:
                    client.answer("Q1")
                self.assertIsNone(error.exception.status_code)


class WindowsLLMClientLoopbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_q1_wire_contract_over_http_and_named_mcp(self) -> None:
        caslib = "Synthetic"
        table_name = "TAIPEI_ARENA_202601_V2"
        row = {
            "event": "2026Energy演唱會",
            "vendor": "合成廠商",
            "event_type": "演唱會",
            "rental_start": "2026-01-01",
            "rental_end": "2026-01-02",
            "row_id": "synthetic",
        }
        frame = DataFrame([row])
        lookup_failed = False

        def retrieve(action, *, table, **_options):
            self.assertEqual(action, "table.fetch")
            self.assertEqual(table, {"name": table_name, "caslib": caslib})
            if lookup_failed:
                raise RuntimeError("synthetic CAS lookup failure")
            result = CASResults({"Fetch": frame})
            result.severity = 0
            return result

        cas = Mock()
        cas.retrieve.side_effect = retrieve
        provider = Mock(spec=ConnectionProvider)
        provider.connect.side_effect = lambda: nullcontext(cas)
        mcp_token = "synthetic-mcp-token"
        mcp_listener = self._listen()
        mcp_port = mcp_listener.getsockname()[1]
        mcp = create_server(
            provider,
            caslib=caslib,
            table_name="DEFAULT_SYNTHETIC",
            approved_table_names=(table_name,),
            search_columns=("event",),
            token=mcp_token,
            port=mcp_port,
        )
        await self._serve(mcp.streamable_http_app(), mcp_listener)

        app = create_app(
            api_token=_TOKEN,
            opencode_client_config=OpenCodeClientConfig(base_url="http://127.0.0.1:14096", model="ollama/test"),
            mcp_client_config=MCPClientConfig(url=f"http://127.0.0.1:{mcp_port}/mcp", token=mcp_token),
        )
        agent = Mock(spec=Agent)
        app.dependency_overrides[get_opencode_agent] = lambda: agent
        received = []

        @app.middleware("http")
        async def capture_request(request: Request, call_next):
            received.append((request.method, request.url.path, request.headers, await request.json()))
            return await call_next(request)

        listener = self._listen()
        origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
        await self._serve(app, listener)

        with httpx.Client(
            auth=("user", "ignored"),
            headers={"X-Caller-Default": "ignored"},
            cookies={"session": "ignored"},
            trust_env=False,
        ) as http_client:
            denied_client = WindowsLLMClient(
                WindowsLLMClientConfig(origin, "wrong-token"), http_client=http_client,
            )
            client = WindowsLLMClient(
                WindowsLLMClientConfig(origin, _TOKEN), http_client=http_client,
            )

            with self.assertRaises(WindowsLLMClientError) as denied:
                await asyncio.to_thread(denied_client.answer, "Q1")
            self.assertEqual(denied.exception.status_code, 401)
            provider.connect.assert_not_called()
            agent.generate.assert_not_awaited()

            with self.assertRaises(WindowsLLMClientError) as invalid:
                await asyncio.to_thread(client.answer, "Q2")
            self.assertEqual(invalid.exception.status_code, 422)
            provider.connect.assert_not_called()
            agent.generate.assert_not_awaited()

            for state, conclusion, data, source in (
                (AnswerState.ANSWERED, _CONCLUSION, row, AnswerSource(caslib, table_name, row["row_id"])),
                (AnswerState.NO_MATCH, "查無符合條件的資料。", row | {"event": "其他活動"},
                 AnswerSource(caslib, table_name)),
                (AnswerState.INDETERMINATE, "資料不足，無法判定。", None, None),
            ):
                with self.subTest(state=state):
                    lookup_failed = data is None
                    if data is not None:
                        frame = DataFrame([data])
                    agent.generate.return_value = conclusion
                    answer = await asyncio.to_thread(client.answer, "Q1")
                    self.assertEqual(answer, WindowsLLMAnswer("Q1", conclusion, state))
                    result, _ = agent.generate.await_args.args
                    self.assertEqual(result.status.value, state.value)
                    self.assertEqual(result.source, source)

            lookup_failed = False
            frame = DataFrame([row])
            agent.generate.side_effect = RuntimeError("private generation detail")
            with self.assertRaises(WindowsLLMClientError) as generation_error:
                await asyncio.to_thread(client.answer, "Q1")
            self.assertEqual(generation_error.exception.status_code, 500)
            self.assertEqual(provider.connect.call_count, 4)
            self.assertEqual(cas.retrieve.call_count, 4)
            self.assertFalse(http_client.is_closed)

        self.assertEqual(len(received), 6)
        method, path, headers, body = received[2]
        self.assertEqual((method, path, body), ("POST", "/v1/answers", {"question_id": "Q1"}))
        self.assertCountEqual(headers.keys(), ("host", "content-length", "authorization", "content-type"))
        self.assertEqual(headers["authorization"], f"Bearer {_TOKEN}")
        self.assertEqual(headers["content-type"], "application/json")

    def _listen(self) -> socket.socket:
        listener = self.enterContext(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
        listener.bind(("127.0.0.1", 0))
        return listener

    async def _serve(self, app, listener: socket.socket) -> None:
        server = uvicorn.Server(uvicorn.Config(
            app, access_log=False, log_level="error", timeout_graceful_shutdown=3,
        ))
        task = asyncio.create_task(server.serve(sockets=[listener]))
        self.addAsyncCleanup(self._stop_server, server, task)
        async with asyncio.timeout(5):
            while not server.started:
                if task.done():
                    task.result()
                    self.fail("Uvicorn exited before becoming ready.")
                await asyncio.sleep(0.01)

    async def _stop_server(self, server: uvicorn.Server, task: asyncio.Task) -> None:
        server.should_exit = True
        await asyncio.wait_for(task, 5)
