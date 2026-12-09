"""Accept a Viya batch through the public entry point and local doubles."""

import json
import unittest
from collections.abc import Callable
from datetime import UTC, datetime

import httpx

from viya_cron.viya_job.batch_runner import (
    BatchWriteError,
    QuestionAnswer,
    QuestionFailure,
    ResultRow,
    run_batch,
)
from viya_cron.viya_job.config import WindowsLLMClientConfig
from viya_cron.viya_job.windows_llm_client import WindowsLLMClient

_QUESTION_IDS = ("Q1", "Q2", "Q3", "Q4", "Q5", "Q6")
_CONCLUSION = " 本機驗收結論。\n保留原文。 "
_TOKEN = "synthetic-batch-test-token"


def _answer(question_id: str, state: str = "Answered") -> dict[str, str]:
    return {"question_id": question_id, "conclusion": _CONCLUSION, "answer_state": state}


class RecordingWriter:
    def __init__(self, events: list[str], error: Exception | None = None) -> None:
        self._events = events
        self._error = error
        self.batches: list[tuple[ResultRow, ...]] = []
        self.called_at: datetime | None = None

    def write_batch(self, rows: tuple[ResultRow, ...]) -> None:
        self.called_at = datetime.now(UTC)
        self._events.append("write")
        self.batches.append(rows)
        if self._error is not None:
            raise self._error


class BatchRunnerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.events: list[str] = []

    def make_client(
        self, respond: Callable[[str], httpx.Response]
    ) -> tuple[WindowsLLMClient, httpx.Client]:
        def handle(request: httpx.Request) -> httpx.Response:
            self.assertEqual((request.method, request.url.path), ("POST", "/v1/answers"))
            question_id = json.loads(request.content)["question_id"]
            self.events.append(question_id)
            return respond(question_id)

        transport = httpx.MockTransport(handle)
        http_client = self.enterContext(httpx.Client(transport=transport, trust_env=False))
        config = WindowsLLMClientConfig("https://windows.example.test", _TOKEN)
        return WindowsLLMClient(config, http_client=http_client), http_client

    def test_six_valid_answers_deliver_one_ordered_batch(self) -> None:
        states = dict(zip(
            _QUESTION_IDS,
            ("Answered", "NoMatch", "Indeterminate", "Indeterminate", "Answered", "Answered"),
        ))
        client, http_client = self.make_client(
            lambda question_id: httpx.Response(200, json=_answer(question_id, states[question_id]))
        )
        writer = RecordingWriter(self.events)
        started_at = datetime.now(UTC)

        summary = run_batch(client, writer)

        self.assertEqual(self.events, [*_QUESTION_IDS, "write"])
        self.assertEqual(summary.delivery_status, "accepted")
        expected = tuple(
            QuestionAnswer(question_id, _CONCLUSION, state)
            for question_id, state in zip(
                _QUESTION_IDS,
                ("已作答", "查無符合條件的資料", "無法判定", "無法判定", "已作答", "已作答"),
            )
        )
        self.assertEqual(summary.questions, expected)
        (rows,) = writer.batches
        written_at = rows[0].written_at
        self.assertIs(written_at.tzinfo, UTC)
        self.assertLessEqual(started_at, written_at)
        self.assertLessEqual(written_at, writer.called_at)
        self.assertEqual(rows, tuple(
            ResultRow(answer.question_id, answer.conclusion, answer.answer_state, written_at)
            for answer in expected
        ))
        self.assertFalse(http_client.is_closed)

    def test_one_bad_answer_omits_only_that_row_and_keeps_running(self) -> None:
        cases = (
            ("http", httpx.Response(503, text=_TOKEN), "HTTP 503", 503),
            ("timeout", httpx.ReadTimeout(_TOKEN), "timed out", None),
            ("transport", httpx.ConnectError(_TOKEN), "request failed", None),
            ("wrong_id", httpx.Response(200, json=_answer("Q3")), "invalid answer", None),
            ("blank", httpx.Response(200, json={**_answer("Q2"), "conclusion": " \n "}),
             "invalid answer", None),
            ("unknown_state", httpx.Response(200, json=_answer("Q2", "Unknown")),
             "invalid answer", None),
            ("failed_state", httpx.Response(200, json=_answer("Q2", "Failed")),
             "invalid answer", None),
        )
        for name, failure, expected_message, status_code in cases:
            with self.subTest(name=name):
                self.events.clear()

                def respond(question_id: str) -> httpx.Response:
                    if question_id != "Q2":
                        return httpx.Response(200, json=_answer(question_id))
                    if isinstance(failure, httpx.RequestError):
                        raise failure
                    return failure

                client, _ = self.make_client(respond)
                writer = RecordingWriter(self.events)

                summary = run_batch(client, writer)

                self.assertEqual(self.events, [*_QUESTION_IDS, "write"])
                self.assertEqual(summary.delivery_status, "accepted")
                self.assertEqual(tuple(item.question_id for item in summary.questions), _QUESTION_IDS)
                error = summary.questions[1]
                self.assertIsInstance(error, QuestionFailure)
                self.assertIn(expected_message, error.error_message)
                self.assertNotIn(_TOKEN, error.error_message)
                self.assertEqual(error.status_code, status_code)
                (rows,) = writer.batches
                self.assertEqual(tuple(row.question_id for row in rows), ("Q1", "Q3", "Q4", "Q5", "Q6"))

    def test_no_valid_answers_skip_the_writer(self) -> None:
        client, _ = self.make_client(lambda _: httpx.Response(500))
        writer = RecordingWriter(self.events)

        summary = run_batch(client, writer)

        self.assertEqual(self.events, list(_QUESTION_IDS))
        self.assertEqual(writer.batches, [])
        self.assertEqual(summary.delivery_status, "skipped")
        self.assertEqual(summary.questions, tuple(
            QuestionFailure(question_id, "Windows LLM returned HTTP 500.", 500)
            for question_id in _QUESTION_IDS
        ))

    def test_writer_rejection_reports_failure_without_losing_answers(self) -> None:
        client, _ = self.make_client(
            lambda question_id: httpx.Response(200, json=_answer(question_id))
        )
        writer = RecordingWriter(self.events, BatchWriteError("rejected"))

        summary = run_batch(client, writer)

        self.assertEqual(self.events, [*_QUESTION_IDS, "write"])
        (rows,) = writer.batches
        self.assertEqual(tuple(row.question_id for row in rows), _QUESTION_IDS)
        self.assertEqual(summary.delivery_status, "failed")
        self.assertEqual(summary.questions, tuple(
            QuestionAnswer(question_id, _CONCLUSION, "已作答") for question_id in _QUESTION_IDS
        ))

    def test_unexpected_writer_error_propagates(self) -> None:
        client, _ = self.make_client(
            lambda question_id: httpx.Response(200, json=_answer(question_id))
        )
        error = RuntimeError("unexpected writer failure")
        writer = RecordingWriter(self.events, error)

        with self.assertRaises(RuntimeError) as raised:
            run_batch(client, writer)

        self.assertIs(raised.exception, error)
        self.assertEqual(self.events, [*_QUESTION_IDS, "write"])
