"""Verify the Windows LLM HTTP contract without a real question processor."""

import asyncio
import os
import socket
import unittest
from unittest.mock import Mock, patch

import httpx
import uvicorn
from fastapi.testclient import TestClient

from viya_cron.windows_llm.presentation.http_api import (
    QuestionConclusion,
    QuestionProcessor,
    create_app,
    get_question_processor,
)


_PATH = "/v1/answers"
_TOKEN_ENV = "VIYA_WINDOWS_LLM_API_TOKEN"
_TOKEN = "synthetic-http-token"
_HEADERS = {"Authorization": f"Bearer {_TOKEN}"}
_REQUEST = {"question_id": "Q1"}
_CONCLUSION = "這是一則用於驗證往返的繁體中文結論。"
_RESPONSE = {"question_id": "Q1", "conclusion": _CONCLUSION}


def _make_app():
    with patch.dict(os.environ, {_TOKEN_ENV: _TOKEN}):
        return create_app()


class WindowsLLMHTTPTests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = _make_app()
        self.processor = Mock(spec=QuestionProcessor)
        self.processor.run.return_value = QuestionConclusion("Q1", _CONCLUSION)
        self.app.dependency_overrides[get_question_processor] = lambda: self.processor
        self.client = self.enterContext(TestClient(self.app))

    def test_startup_requires_a_token(self) -> None:
        for environment in ({}, {_TOKEN_ENV: "  "}):
            with self.subTest(environment=environment):
                with patch.dict(os.environ, environment, clear=True):
                    with self.assertRaisesRegex(ValueError, _TOKEN_ENV):
                        create_app()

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
        app = _make_app()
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
