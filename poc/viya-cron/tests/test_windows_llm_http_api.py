"""Verify the Windows LLM HTTP contract without a real question processor."""

import asyncio
import os
import socket
import unittest
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Annotated
from unittest.mock import AsyncMock, Mock, call, patch

import httpx
import uvicorn
from anyio import create_memory_object_stream
from fastapi import Depends
from fastapi.testclient import TestClient
from mcp import ClientSession, McpError

from viya_cron.windows_llm.agent import Agent, AgentContext
from viya_cron.windows_llm.answer_pipeline import AnswerResult, AnswerStatus
from viya_cron.windows_llm.opencode_agent import OpenCodeAgent
from viya_cron.windows_llm.opencode_agent.client import OpenCodeClient
from viya_cron.windows_llm.presentation.http_api import (
    MCPClientConfig,
    OpenCodeClientConfig,
    QuestionConclusion,
    QuestionProcessor,
    create_app,
    get_question_processor,
)
from viya_cron.windows_llm.presentation.http_api import app as http_api_app
from viya_cron.windows_llm.presentation.http_api.bootstrap import bootstrap_app
from viya_cron.windows_llm.presentation.http_api.dependencies import (
    get_http_client,
    get_mcp_client_config,
    get_mcp_session,
    get_opencode_agent,
    get_opencode_client,
    get_opencode_client_config,
)
from viya_cron.windows_llm.presentation.http_api.dependencies import providers


_PATH = "/v1/answers"
_TOKEN_ENV = "VIYA_WINDOWS_LLM_API_TOKEN"
_TOKEN = "synthetic-http-token"
_HEADERS = {"Authorization": f"Bearer {_TOKEN}"}
_REQUEST = {"question_id": "Q1"}
_CONCLUSION = "這是一則用於驗證往返的繁體中文結論。"
_RESPONSE = {"question_id": "Q1", "conclusion": _CONCLUSION}
_OPENCODE_CLIENT_CONFIG = OpenCodeClientConfig(base_url="http://127.0.0.1:14096", model="ollama/test")
_MCP_CLIENT_CONFIG = MCPClientConfig(url="http://127.0.0.1:18766/mcp", token="synthetic-mcp-token")


def _make_app(
    *,
    opencode_client_config: OpenCodeClientConfig = _OPENCODE_CLIENT_CONFIG,
    mcp_client_config: MCPClientConfig = _MCP_CLIENT_CONFIG,
):
    return create_app(
        api_token=_TOKEN,
        opencode_client_config=opencode_client_config,
        mcp_client_config=mcp_client_config,
    )


class WindowsLLMAppConstructionTests(unittest.TestCase):
    def test_factory_requires_all_arguments(self) -> None:
        arguments = {
            "api_token": _TOKEN,
            "opencode_client_config": _OPENCODE_CLIENT_CONFIG,
            "mcp_client_config": _MCP_CLIENT_CONFIG,
        }
        for name in arguments:
            with self.subTest(name=name), self.assertRaisesRegex(TypeError, name):
                create_app(**{key: value for key, value in arguments.items() if key != name})

    def test_factory_rejects_invalid_config_types(self) -> None:
        for name in ("opencode_client_config", "mcp_client_config"):
            for value in (None, object()):
                arguments = {
                    "api_token": _TOKEN,
                    "opencode_client_config": _OPENCODE_CLIENT_CONFIG,
                    "mcp_client_config": _MCP_CLIENT_CONFIG,
                }
                arguments[name] = value
                with self.subTest(name=name, value=value), self.assertRaisesRegex(TypeError, name):
                    create_app(**arguments)

    def test_factory_rejects_invalid_tokens(self) -> None:
        for token in (None, 42, "", "  "):
            with self.subTest(token=token), self.assertRaisesRegex(ValueError, "api_token"):
                create_app(
                    api_token=token,
                    opencode_client_config=_OPENCODE_CLIENT_CONFIG,
                    mcp_client_config=_MCP_CLIENT_CONFIG,
                )

    def test_bootstrap_reads_the_token_on_each_call(self) -> None:
        settings = {
            "opencode_client_config": _OPENCODE_CLIENT_CONFIG,
            "mcp_client_config": _MCP_CLIENT_CONFIG,
        }
        other_token = "second-synthetic-http-token"
        with patch.dict(os.environ, {_TOKEN_ENV: _TOKEN}):
            first_app = bootstrap_app(**settings)
        with patch.dict(os.environ, {_TOKEN_ENV: other_token}):
            second_app = bootstrap_app(**settings)

        for app, expected in ((first_app, _TOKEN), (second_app, other_token)):
            with self.subTest(expected=expected), TestClient(app) as client:
                accepted = client.post(_PATH, headers={"Authorization": f"Bearer {expected}"}, json={})
                denied = client.post(_PATH, headers={"Authorization": f"Bearer {_MCP_CLIENT_CONFIG.token}"}, json={})
                self.assertEqual(accepted.status_code, 422)
                self.assertEqual(denied.status_code, 401)

    def test_bootstrap_requires_a_token_in_the_environment(self) -> None:
        for environment in ({}, {_TOKEN_ENV: "  "}):
            with self.subTest(environment=environment), patch.dict(os.environ, environment, clear=True):
                with self.assertRaisesRegex(ValueError, "api_token"):
                    bootstrap_app(
                        opencode_client_config=_OPENCODE_CLIENT_CONFIG,
                        mcp_client_config=_MCP_CLIENT_CONFIG,
                    )

    def test_factory_uses_the_explicit_token_with_a_different_environment_token(self) -> None:
        with patch.dict(os.environ, {_TOKEN_ENV: _MCP_CLIENT_CONFIG.token}), TestClient(_make_app()) as client:
            accepted = client.post(_PATH, headers=_HEADERS, json={})
            denied = client.post(_PATH, headers={"Authorization": f"Bearer {_MCP_CLIENT_CONFIG.token}"}, json={})
            self.assertEqual(accepted.status_code, 422)
            self.assertEqual(denied.status_code, 401)


class WindowsLLMHTTPTests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = _make_app()
        self.processor = Mock(spec=QuestionProcessor)
        self.processor.run.return_value = QuestionConclusion("Q1", _CONCLUSION)
        self.app.dependency_overrides[get_question_processor] = lambda: self.processor
        self.client = self.enterContext(TestClient(self.app))

    def test_valid_request_returns_the_original_conclusion_and_dispatches_once(self) -> None:
        response = self.client.post(_PATH, headers=_HEADERS, json=_REQUEST)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), _RESPONSE)
        self.processor.run.assert_called_once_with("Q1")

    def test_authentication_runs_before_json_parsing(self) -> None:
        for credentials in ({}, {"Authorization": "Bearer invalid"}):
            with self.subTest(credentials=credentials):
                response = self.client.post(
                    _PATH,
                    headers={"Content-Type": "application/json", **credentials},
                    content="{",
                )

                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")
                self.assertEqual(response.json(), {"detail": "unauthorized"})
        self.processor.run.assert_not_called()

    def test_invalid_requests_do_not_dispatch(self) -> None:
        for body in ({}, {"question_id": "Q2"}, {"question_id": "Q1", "extra": True}):
            with self.subTest(body=body):
                response = self.client.post(_PATH, headers=_HEADERS, json=body)

                self.assertEqual(response.status_code, 422)
                self.assertEqual(response.json(), {"detail": "invalid_request"})
        response = self.client.post(
            _PATH, headers={"Content-Type": "application/json", **_HEADERS}, content="{"
        )
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json(), {"detail": "invalid_request"})
        self.processor.run.assert_not_called()

    def test_unconfigured_provider_preserves_validation_errors(self) -> None:
        self.app.dependency_overrides.clear()

        invalid = self.client.post(_PATH, headers=_HEADERS, json={})
        valid = self.client.post(_PATH, headers=_HEADERS, json=_REQUEST)

        self.assertEqual(invalid.status_code, 422)
        self.assertEqual(invalid.json(), {"detail": "invalid_request"})
        self.assertEqual(valid.status_code, 500)
        self.assertEqual(valid.json(), {"detail": "internal_error"})
        self.processor.run.assert_not_called()

    def test_processing_error_is_masked(self) -> None:
        self.processor.run.side_effect = RuntimeError("private processor detail")

        response = self.client.post(_PATH, headers=_HEADERS, json=_REQUEST)

        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json(), {"detail": "internal_error"})
        self.processor.run.assert_called_once_with("Q1")

    def test_invalid_results_are_masked(self) -> None:
        for result in (QuestionConclusion("Q2", _CONCLUSION), QuestionConclusion("Q1", " ")):
            with self.subTest(result=result):
                self.processor.run.reset_mock(return_value=True)
                self.processor.run.return_value = result

                response = self.client.post(_PATH, headers=_HEADERS, json=_REQUEST)

                self.assertEqual(response.status_code, 500)
                self.assertEqual(response.json(), {"detail": "internal_error"})
                self.processor.run.assert_called_once_with("Q1")


class WindowsLLMHTTPLoopbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_uvicorn_loopback(self) -> None:
        with patch.dict(os.environ, {_TOKEN_ENV: _TOKEN}):
            app = bootstrap_app(
                opencode_client_config=_OPENCODE_CLIENT_CONFIG,
                mcp_client_config=_MCP_CLIENT_CONFIG,
            )
        processor = Mock(spec=QuestionProcessor)
        processor.run.return_value = QuestionConclusion("Q1", _CONCLUSION)
        app.dependency_overrides[get_question_processor] = lambda: processor

        listener = self.enterContext(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(
            app, access_log=False, log_level="error", timeout_graceful_shutdown=3,
        ))
        server_task = asyncio.create_task(server.serve(sockets=[listener]))
        self.addAsyncCleanup(self._stop_server, server, server_task)
        async with asyncio.timeout(5):
            while not server.started:
                if server_task.done():
                    server_task.result()
                    self.fail("Uvicorn exited before becoming ready.")
                await asyncio.sleep(0.01)

        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
            denied = await client.post(_PATH, json=_REQUEST)
            response = await client.post(_PATH, headers=_HEADERS, json=_REQUEST)

        self.assertEqual(denied.status_code, 401)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), _RESPONSE)
        processor.run.assert_called_once_with("Q1")

    async def _stop_server(self, server: uvicorn.Server, task: asyncio.Task) -> None:
        server.should_exit = True
        await asyncio.wait_for(task, 5)

    async def test_overlapping_agent_requests_keep_their_opencode_sessions_separate(self) -> None:
        config = OpenCodeClientConfig(base_url="http://127.0.0.1:14096", model="ollama/test")
        app = _make_app(opencode_client_config=config)
        sessions = iter(("first", "second"))
        generating = {session: asyncio.Event() for session in ("first", "second")}
        finish_second = asyncio.Event()
        calls = []

        async def respond(request: httpx.Request) -> httpx.Response:
            path = request.url.path
            calls.append((request.method, path))
            if path == "/session":
                return httpx.Response(200, json={"id": next(sessions)})
            if path.endswith("/message"):
                session = path.split("/")[2]
                generating[session].set()
                if session == "first":
                    await asyncio.Event().wait()
                await finish_second.wait()
                return httpx.Response(200, json={
                    "info": {
                        "role": "assistant", "sessionID": session, "agent": "viya-cron-answer",
                        "providerID": "ollama", "modelID": "test",
                    },
                    "parts": [{"type": "text", "text": _CONCLUSION}],
                })
            return httpx.Response(200, json=True)

        @app.get("/test/agent")
        async def consume(agent: Annotated[Agent, Depends(get_opencode_agent)]) -> dict:
            result = AnswerResult("Q1", AnswerStatus.NO_MATCH)
            return {"conclusion": await agent.generate(result, AgentContext("固定題文"))}

        pool = httpx.AsyncClient(base_url=config.base_url, transport=httpx.MockTransport(respond))
        pool.aclose = AsyncMock(wraps=pool.aclose)
        factory = Mock(return_value=pool)
        with patch.object(http_api_app, "httpx", Mock(AsyncClient=factory)):
            async with app.router.lifespan_context(app), httpx.AsyncClient(
                base_url="http://test", transport=httpx.ASGITransport(app=app)
            ) as caller:
                async with asyncio.timeout(2):
                    first = asyncio.create_task(caller.get("/test/agent"))
                    await generating["first"].wait()
                    second = asyncio.create_task(caller.get("/test/agent"))
                    await generating["second"].wait()
                    first.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await first
                    self.assertFalse(second.done())
                    finish_second.set()
                    self.assertEqual((await second).json(), {"conclusion": _CONCLUSION})
                self.assertFalse(pool.is_closed)
            pool.aclose.assert_awaited_once_with()
            self.assertTrue(pool.is_closed)

        factory.assert_called_once()
        self.assertEqual(calls, [
            ("POST", "/session"), ("POST", "/session/first/message"),
            ("POST", "/session"), ("POST", "/session/second/message"),
            ("POST", "/session/first/abort"), ("DELETE", "/session/first"),
            ("DELETE", "/session/second"),
        ])


class WindowsLLMHTTPDependencyTests(unittest.TestCase):
    def test_http_pool_is_shared_by_requests_and_closed_once_per_lifespan(self) -> None:
        config = OpenCodeClientConfig(base_url="http://127.0.0.1:14096", model="ollama/test", timeout=27)
        app = _make_app(opencode_client_config=config)
        second_app = _make_app(opencode_client_config=config)
        received = []

        def consume(client: Annotated[httpx.AsyncClient, Depends(get_http_client)]) -> dict:
            received.append(client)
            return {"session_url": str(client.build_request("POST", "/session").url),
                    "timeout": client.timeout.read}

        app.get("/test/pool")(consume)
        second_app.get("/test/pool")(consume)

        def track_client(**kwargs):
            client = httpx.AsyncClient(**kwargs)
            client.aclose = AsyncMock(wraps=client.aclose)
            return client

        factory = Mock(side_effect=track_client)
        with patch.object(http_api_app, "httpx", Mock(AsyncClient=factory)):
            with TestClient(app) as first, TestClient(second_app) as second:
                self.assertEqual(first.get("/test/pool").json(), {
                    "session_url": f"{config.base_url}/session", "timeout": config.timeout,
                })
                self.assertEqual(first.get("/test/pool").status_code, 200)
                self.assertEqual(second.get("/test/pool").status_code, 200)
                self.assertIs(received[0], received[1])
                self.assertIsNot(received[0], received[2])
                received[0].aclose.assert_not_awaited()
            for client in (received[0], received[2]):
                client.aclose.assert_awaited_once_with()
                self.assertTrue(client.is_closed)
            self.assertIsNone(app.state.http_client)
            self.assertIsNone(second_app.state.http_client)

            with TestClient(app) as restarted:
                self.assertEqual(restarted.get("/test/pool").status_code, 200)
                self.assertIsNot(received[0], received[3])
            received[3].aclose.assert_awaited_once_with()
            self.assertIsNone(app.state.http_client)

        self.assertEqual(factory.call_args_list, [
            call(base_url=config.base_url, timeout=config.timeout, trust_env=False)
        ] * 3)

    def test_opencode_agent_composes_with_the_pool_and_overridden_model(self) -> None:
        config = OpenCodeClientConfig(base_url="http://127.0.0.1:14096", model="ollama/startup")
        replacement = OpenCodeClientConfig(base_url="http://127.0.0.1:24096", model="ollama/override")
        app = _make_app(opencode_client_config=config)
        app.dependency_overrides[get_opencode_client_config] = lambda: replacement
        resolved_agents = []
        resolved_clients = []

        @app.get("/test/agent")
        async def consume(
            agent: Annotated[Agent, Depends(get_opencode_agent)],
            client: Annotated[OpenCodeClient, Depends(get_opencode_client)],
        ) -> dict:
            resolved_agents.append(agent)
            resolved_clients.append(client)
            result = AnswerResult("Q1", AnswerStatus.NO_MATCH)
            return {"conclusion": await agent.generate(result, AgentContext("固定題文"))}

        with (
            patch.object(providers, "OpenCodeClient", wraps=OpenCodeClient) as make_client,
            patch.object(providers, "OpenCodeAgent", wraps=OpenCodeAgent) as make_agent,
            patch.object(OpenCodeClient, "answer_once", return_value=_CONCLUSION) as answer_once,
            TestClient(app) as test_client,
        ):
            self.assertEqual(test_client.get("/test/agent").json(), {"conclusion": _CONCLUSION})
            pool = app.state.http_client
            self.assertEqual(str(pool.base_url), config.base_url)
            make_client.assert_called_once_with(client=pool, model=replacement.model)
            make_agent.assert_called_once_with(client=resolved_clients[0])
            self.assertIsInstance(resolved_agents[0], OpenCodeAgent)
            answer_once.assert_awaited_once()

    def test_agent_override_skips_the_opencode_client_provider(self) -> None:
        app = _make_app()
        agent = Mock(spec=Agent)
        replacement = Mock(return_value=agent)
        app.dependency_overrides[get_opencode_agent] = lambda: replacement()

        @app.get("/test/agent")
        def consume(injected: Annotated[Agent, Depends(get_opencode_agent)]) -> dict:
            self.assertIs(injected, agent)
            return {}

        with patch.object(providers, "OpenCodeClient") as make_client, TestClient(app) as client:
            self.assertEqual(client.get("/test/agent").status_code, 200)
            self.assertFalse(app.state.http_client.is_closed)
            make_client.assert_not_called()
        replacement.assert_called_once_with()

    def test_http_pool_requires_an_active_lifespan(self) -> None:
        app = _make_app()

        @app.get("/test/pool")
        def consume_http(_: Annotated[httpx.AsyncClient, Depends(get_http_client)]) -> dict:
            self.fail("The HTTP client must not reach the consumer outside the app lifespan.")

        client = TestClient(app)
        self.addCleanup(client.close)
        with self.assertRaisesRegex(RuntimeError, "OpenCode HTTP client is unavailable"):
            client.get("/test/pool")

    def test_startup_uses_local_settings_without_external_requests(self) -> None:
        app = _make_app()

        @app.get("/test/config")
        def consume(
            opencode: Annotated[OpenCodeClientConfig, Depends(get_opencode_client_config)],
            mcp: Annotated[MCPClientConfig, Depends(get_mcp_client_config)],
        ) -> dict:
            self.assertIs(opencode, _OPENCODE_CLIENT_CONFIG)
            self.assertIs(mcp, _MCP_CLIENT_CONFIG)
            return {}

        with (
            patch.object(httpx.AsyncClient, "send") as send,
            patch.object(providers, "streamable_http_client") as mcp_transport,
            TestClient(app),
        ):
            send.assert_not_awaited()
            mcp_transport.assert_not_called()

        with TestClient(app) as client:
            self.assertEqual(client.get("/test/config").status_code, 200)

    def test_opencode_client_config_validates_url_model_and_timeout(self) -> None:
        settings = {"base_url": "https://opencode.example.test", "model": "ollama/test", "timeout": 2}
        self.assertEqual(OpenCodeClientConfig(**settings).base_url, settings["base_url"])
        for name, value in (
            ("base_url", "relative/path"),
            ("base_url", "ftp://opencode.example.test"),
            ("base_url", "http://"),
            ("base_url", "http://opencode.example.test:65536"),
            ("model", "openai/test"),
            ("model", "ollama/ "),
            ("timeout", 0),
            ("timeout", float("inf")),
            ("timeout", "2"),
        ):
            message = "ollama/<model>" if name == "model" else name
            with self.subTest(name=name, value=value), self.assertRaisesRegex(ValueError, message):
                OpenCodeClientConfig(**(settings | {name: value}))

    def test_mcp_uses_its_own_config_and_releases_request_resources(self) -> None:
        mcp = MCPClientConfig(url="http://127.0.0.1:18766/mcp", token="mcp-synthetic", timeout=0.05)
        override = MCPClientConfig(
            url="http://127.0.0.1:28766/mcp", token="mcp-override", timeout=0.025
        )
        self.assertNotIn(override.token, repr(override))
        app = _make_app(
            opencode_client_config=OpenCodeClientConfig(
                base_url="http://127.0.0.1:14096", model="ollama/test"
            ),
            mcp_client_config=mcp,
        )
        app.dependency_overrides[get_mcp_client_config] = lambda: override
        events = []
        consumed = []
        session_objects = []
        transport_clients = []
        reader, writer = object(), object()

        @asynccontextmanager
        async def client_context():
            events.append("client enter")
            client = object()
            transport_clients.append(client)
            try:
                yield client
            finally:
                events.append("client exit")

        @asynccontextmanager
        async def transport_context():
            events.append("transport enter")
            try:
                yield reader, writer, None
            finally:
                events.append("transport exit")

        @asynccontextmanager
        async def session_context():
            class Session:
                async def initialize(self) -> None:
                    events.append("initialize")
                    if outcome == "initialize fails":
                        raise ValueError("MCP test initialization failure")
                    if outcome == "initialize times out":
                        await asyncio.sleep(60)

            session = Session()
            session_objects.append(session)
            events.append("session enter")
            try:
                yield session
            finally:
                events.append("session exit")

        @app.get("/test/mcp")
        async def consume(session: Annotated[ClientSession, Depends(get_mcp_session)]) -> dict:
            consumed.append(session)
            events.append("consumer")
            if outcome == "consumer fails":
                raise ValueError("MCP test consumer failure")
            return {}

        make_async_client = Mock(side_effect=lambda **_: client_context())
        make_transport = Mock(side_effect=lambda *_, **__: transport_context())
        make_session = Mock(side_effect=lambda *_, **__: session_context())
        with (
            patch.object(providers, "httpx", Mock(AsyncClient=make_async_client)),
            patch.object(providers, "streamable_http_client", make_transport),
            patch.object(providers, "ClientSession", make_session),
            TestClient(app) as client,
        ):
            for outcome in ("success", "success", "consumer fails",
                            "initialize fails", "initialize times out"):
                with self.subTest(outcome=outcome):
                    events.clear()
                    if outcome == "success":
                        self.assertEqual(client.get("/test/mcp").status_code, 200)
                    elif outcome == "initialize times out":
                        with self.assertRaises(TimeoutError):
                            client.get("/test/mcp")
                    else:
                        with self.assertRaisesRegex(ValueError, "MCP test"):
                            client.get("/test/mcp")

                    expected = ["client enter", "transport enter", "session enter", "initialize"]
                    if outcome in ("success", "consumer fails"):
                        expected.append("consumer")
                    self.assertEqual(events, expected + [
                        "session exit", "transport exit", "client exit",
                    ])
                    make_async_client.assert_called_with(
                        headers={"Authorization": f"Bearer {override.token}"},
                        timeout=override.timeout,
                        trust_env=False,
                    )
                    make_transport.assert_called_with(
                        override.url, http_client=transport_clients[-1]
                    )
                    make_session.assert_called_with(
                        reader, writer, read_timeout_seconds=timedelta(seconds=override.timeout)
                    )

        self.assertEqual(consumed, session_objects[:3])
        self.assertEqual(len(set(session_objects)), 5)

    def test_mcp_tool_call_uses_the_session_response_timeout(self) -> None:
        config = MCPClientConfig(url="http://127.0.0.1:18766/mcp", token="mcp-synthetic", timeout=0.025)
        app = _make_app(mcp_client_config=config)
        events = []

        @asynccontextmanager
        async def transport(*_, **__):
            incoming, reader = create_memory_object_stream(1)
            writer, outgoing = create_memory_object_stream(1)
            try:
                async with incoming, reader, writer, outgoing:
                    yield reader, writer, None
            finally:
                events.append("transport closed")

        @app.get("/test/mcp/timeout")
        async def consume(session: Annotated[ClientSession, Depends(get_mcp_session)]) -> dict:
            async with asyncio.timeout(1):
                with self.assertRaises(McpError) as error:
                    await session.call_tool("read_cas_table")
            return {"code": error.exception.error.code}

        with (
            patch.object(providers, "streamable_http_client", transport),
            patch.object(ClientSession, "initialize", new_callable=AsyncMock) as initialize,
            TestClient(app) as client,
        ):
            self.assertEqual(client.get("/test/mcp/timeout").json(), {"code": 408})
            initialize.assert_awaited_once()
        self.assertEqual(events, ["transport closed"])

    def test_mcp_client_config_accepts_only_valid_loopback_url_bearer_and_timeout(self) -> None:
        defaults = {"url": "http://127.0.0.1:18766/mcp", "token": "synthetic-token"}
        for invalid in (
            {"url": "http://localhost:18766/mcp"},
            {"url": "http://127.0.0.1:0/mcp"},
            {"url": "http://127.0.0.1:invalid/mcp"},
            {"token": "two words"},
            {"token": "非 ASCII"},
            {"timeout": 0},
            {"timeout": float("inf")},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                MCPClientConfig(**(defaults | invalid))
