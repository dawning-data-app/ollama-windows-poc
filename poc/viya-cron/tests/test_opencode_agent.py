import asyncio
import inspect
import json
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

import httpx
from anyio import CancelScope

from viya_cron.windows_llm.agent import Agent, AgentContext
from viya_cron.windows_llm.answer_pipeline import (
    AnswerEvidence,
    AnswerReason,
    AnswerResult,
    AnswerSource,
    AnswerStatus,
    CoverageAnswer,
    OverlapDay,
    OverlapsAnswer,
    RentalAnswer,
    RentalCountsAnswer,
    RentalRecord,
    RentalSegment,
    SegmentedRentalAnswer,
    UncoveredAnswer,
    UncoveredRange,
)
from viya_cron.windows_llm.opencode_agent import AgentGenerationError, OpenCodeAgent
from viya_cron.windows_llm.opencode_agent.client import OpenCodeClient
from viya_cron.windows_llm.opencode_agent.schema import AgentResponseSchema

_SESSION = "/session/ses_example"
_QUESTION = AgentContext("請問這幾天有租用紀錄嗎？")
_RESULT = AnswerResult("Q1", AnswerStatus.NO_MATCH)
_SUCCESS = [("POST", "/session"), ("POST", f"{_SESSION}/message"), ("DELETE", _SESSION)]


def assistant_reply(**changes):
    reply = {
        "info": {
            "role": "assistant",
            "sessionID": "ses_example",
            "agent": "viya-cron-answer",
            "providerID": "ollama",
            "modelID": "qwen-test",
            "structured": {"state": "answered", "answer": " 這幾天沒有資料。\n可租性仍待確認。 "},
        },
        "parts": [
            {"type": "reasoning", "text": "hidden"},
            {"type": "tool", "tool": "StructuredOutput", "state": {"status": "completed"}},
        ],
    }
    reply.update(changes)
    return reply


class OpenCodeAgentTests(unittest.IsolatedAsyncioTestCase):
    def make_agent(self, *, create=None, message=None, end=None):
        requests = []

        async def respond(request):
            requests.append(request)
            path = request.url.path
            if path == "/session":
                response = create(request) if create else httpx.Response(200, json={"id": "ses_example"})
            elif path.endswith("/message"):
                response = message(request) if message else httpx.Response(200, json=assistant_reply())
            else:
                response = end(request) if end else httpx.Response(200, json=True)
            if inspect.isawaitable(response):
                return await response
            return response

        client = httpx.AsyncClient(
            base_url="http://127.0.0.1:4096",
            timeout=120.0,
            transport=httpx.MockTransport(respond),
        )
        self.addAsyncCleanup(client.aclose)
        opencode = OpenCodeClient(client=client, model="ollama/qwen-test")
        agent: Agent = OpenCodeAgent(client=opencode)
        return agent, client, requests

    def assert_calls(self, requests, expected):
        self.assertEqual([(r.method, r.url.path) for r in requests], expected)

    def test_legacy_imports_resolve_to_the_agent_definitions(self):
        subprocess.run(
            [
                sys.executable,
                "-c",
                """from viya_cron.windows_llm.opencode_agent import AgentGenerationError, OpenCodeAgent
from viya_cron.windows_llm.opencode_agent import agent

assert AgentGenerationError is agent.AgentGenerationError
assert OpenCodeAgent is agent.OpenCodeAgent
""",
            ],
            check=True,
        )

    async def test_agent_passes_facts_to_injected_client_in_one_call(self):
        client = Mock(spec=OpenCodeClient)
        client.answer_once.return_value = AgentResponseSchema(
            state="answered", answer="這幾天沒有資料。"
        )

        agent = OpenCodeAgent(client=client)

        self.assertEqual(await agent.generate(_RESULT, _QUESTION), "這幾天沒有資料。")
        client.answer_once.assert_awaited_once()
        facts = client.answer_once.await_args.kwargs["facts"]
        self.assertEqual(facts, {
            "question_text": _QUESTION.question_text,
            "question_id": _RESULT.question_id,
            "status": _RESULT.status.value,
            "answer": None,
            "reason": None,
        })

    async def test_sends_six_answer_types_and_preserves_all_result_statuses(self):
        answer_cases = (
            ("Q1", RentalAnswer("合成廠商", "演出", "2026-01-05", "2026-01-11"), "vendor"),
            ("Q2", SegmentedRentalAnswer(
                ("合成廠商",), (RentalSegment("合成廠商", "2026-07-01", "2026-07-02", 2, "row-2"),), 2
            ), "segments"),
            ("Q3", RentalCountsAnswer({"演出": 2}, {"2026-01": 2}, 2, 2, ("2026-01",)), "by_month"),
            ("Q4", OverlapsAnswer((
                OverlapDay("2026-08-01", 2, (RentalRecord("合成活動", "row-4"),)),
            )), "dates"),
            ("Q5", UncoveredAnswer((UncoveredRange("2026-10-01", "2026-10-02", 2),), 2), "ranges"),
            ("Q6", CoverageAnswer("2026-01", "2026-10", None), "coverage_end"),
        )
        for question_id, answer, key in answer_cases:
            with self.subTest(question_id=question_id):
                status = AnswerStatus.INDETERMINATE if question_id == "Q6" else AnswerStatus.ANSWERED
                reason = AnswerReason.INSUFFICIENT_COVERAGE if question_id == "Q6" else None
                result = AnswerResult(
                    question_id, status, answer, AnswerSource("approved", "rentals", "row-1"),
                    reason, AnswerEvidence(("row-1",)),
                )
                agent, client, requests = self.make_agent()
                self.assertEqual(await agent.generate(result, _QUESTION), "這幾天沒有資料。\n可租性仍待確認。")
                self.assert_calls(requests, _SUCCESS)
                body = json.loads(requests[1].content)
                self.assertNotIn("system", body)
                self.assertEqual(body["format"]["type"], "json_schema")
                self.assertEqual(body["format"]["schema"], AgentResponseSchema.model_json_schema())
                self.assertCountEqual(body["format"]["schema"]["required"], ["state", "answer"])
                self.assertEqual(body["agent"], "viya-cron-answer")
                self.assertEqual(body["model"], {"providerID": "ollama", "modelID": "qwen-test"})
                self.assertEqual(body["parts"][0]["type"], "text")
                facts = json.loads(body["parts"][0]["text"])
                self.assertEqual(set(facts), {"question_text", "question_id", "status", "answer", "reason"})
                self.assertEqual(facts["question_text"], _QUESTION.question_text)
                self.assertEqual(facts["question_id"], question_id)
                self.assertEqual(facts["status"], status.value)
                self.assertEqual(facts["reason"], reason.value if reason is not None else None)
                self.assertIn(key, facts["answer"])
                self.assertNotIn("row_id", body["parts"][0]["text"])
                self.assertFalse(client.is_closed)

        for status, reason in (
            (AnswerStatus.NO_MATCH, None),
            (AnswerStatus.FAILED, AnswerReason.INVALID_QUESTION_ID),
            (AnswerStatus.INDETERMINATE, AnswerReason.QUERY_FAILED),
        ):
            with self.subTest(status=status):
                agent, _, requests = self.make_agent()
                await agent.generate(AnswerResult("Q1", status, reason=reason), _QUESTION)
                facts = json.loads(json.loads(requests[1].content)["parts"][0]["text"])
                self.assertEqual(facts["status"], status.value)
                self.assertEqual(facts["reason"], reason.value if reason is not None else None)
                self.assertIsNone(facts["answer"])

    async def test_client_can_be_reused_for_a_new_session(self):
        sessions = iter(("ses_first", "ses_second"))
        current = None

        def create(_request):
            nonlocal current
            current = next(sessions)
            return httpx.Response(200, json={"id": current})

        def message(_request):
            reply = assistant_reply()
            reply["info"]["sessionID"] = current
            return httpx.Response(200, json=reply)

        agent, client, requests = self.make_agent(create=create, message=message)
        for _ in range(2):
            await agent.generate(_RESULT, _QUESTION)
        self.assert_calls(requests, [
            ("POST", "/session"), ("POST", "/session/ses_first/message"), ("DELETE", "/session/ses_first"),
            ("POST", "/session"), ("POST", "/session/ses_second/message"), ("DELETE", "/session/ses_second"),
        ])
        self.assertFalse(client.is_closed)

    async def test_creation_failure_does_not_abort_or_delete_an_unknown_session(self):
        for response in (httpx.Response(503), httpx.Response(200, json={"id": "../other"})):
            with self.subTest(response=response):
                agent, client, requests = self.make_agent(create=lambda _: response)
                with self.assertRaises(AgentGenerationError):
                    await agent.generate(_RESULT, _QUESTION)
                self.assert_calls(requests, [("POST", "/session")])
                self.assertFalse(client.is_closed)

    async def test_creation_timeout_keeps_cause_without_cleaning_an_unknown_session(self):
        def time_out(request):
            raise httpx.ReadTimeout("session creation still running", request=request)

        agent, _, requests = self.make_agent(create=time_out)
        with self.assertRaisesRegex(AgentGenerationError, "timed out") as raised:
            await agent.generate(_RESULT, _QUESTION)
        self.assertIsInstance(raised.exception.__cause__, httpx.ReadTimeout)
        self.assertEqual(raised.exception.__notes__, [
            "OpenCode session cleanup skipped because no valid session ID was received.",
        ])
        self.assert_calls(requests, [("POST", "/session")])

    async def test_cancelled_creation_reports_unknown_session(self):
        creating = asyncio.Event()

        async def create(_request):
            creating.set()
            await asyncio.Event().wait()

        agent, _, requests = self.make_agent(create=create)
        task = asyncio.create_task(agent.generate(_RESULT, _QUESTION))
        async with asyncio.timeout(2):
            await creating.wait()
            task.cancel("cancelled during creation")
            with self.assertRaisesRegex(asyncio.CancelledError, "cancelled during creation") as raised:
                await task
        self.assertEqual(raised.exception.__notes__, [
            "OpenCode session cleanup skipped because no valid session ID was received.",
        ])
        self.assert_calls(requests, [("POST", "/session")])

    async def test_invalid_answer_is_not_returned_and_session_is_deleted(self):
        responses = [
            httpx.Response(500),
            httpx.Response(307, headers={"Location": "/different"}),
            httpx.Response(200, content=b"not JSON"),
            httpx.Response(200, json=assistant_reply(info={})),
            httpx.Response(200, json=assistant_reply(parts=[{"type": "text", "text": 10}])),
            httpx.Response(200, json=assistant_reply(parts=[{"type": "tool"}])),
        ]
        plain_text = assistant_reply(parts=[{"type": "text", "text": "這幾天沒有資料。"}])
        del plain_text["info"]["structured"]
        responses.append(httpx.Response(200, json=plain_text))
        for structured in (
            None,
            {},
            {"state": "answered"},
            {"answer": "這幾天沒有資料。"},
            {"state": "unknown", "answer": None},
            {"state": "answered", "answer": 10},
            {"state": "answered", "answer": None},
            {"state": "answered", "answer": "  \n "},
            {"state": "no_answer", "answer": "這幾天沒有資料。"},
        ):
            reply = assistant_reply()
            reply["info"]["structured"] = structured
            responses.append(httpx.Response(200, json=reply))
        for changes in (
            {"agent": "different"}, {"modelID": "different"}, {"sessionID": "ses_other"},
            {"error": {"name": "ProviderAuthError"}}, {"finish": "length"},
        ):
            reply = assistant_reply()
            reply["info"].update(changes)
            responses.append(httpx.Response(200, json=reply))

        for response in responses:
            with self.subTest(body=response.content):
                agent, client, requests = self.make_agent(message=lambda _: response)
                with self.assertRaises(AgentGenerationError):
                    await agent.generate(_RESULT, _QUESTION)
                self.assert_calls(requests, _SUCCESS)
                self.assertFalse(client.is_closed)

    async def test_no_answer_reaches_the_caller_after_session_cleanup(self):
        reply = assistant_reply()
        reply["info"]["structured"] = {"state": "no_answer", "answer": None}

        def respond(_request):
            return httpx.Response(200, json=reply)

        agent, http, requests = self.make_agent(message=respond)
        client = OpenCodeClient(client=http, model="ollama/qwen-test")
        result = await client.answer_once(title="test", agent="viya-cron-answer", facts={})
        self.assertEqual(result, AgentResponseSchema(state="no_answer", answer=None))
        self.assert_calls(requests, _SUCCESS)

        with self.assertRaisesRegex(AgentGenerationError, "agent reported no answer"):
            await agent.generate(_RESULT, _QUESTION)
        self.assert_calls(requests, _SUCCESS * 2)

    async def test_timeout_aborts_then_deletes_and_preserves_timeout_on_cleanup_errors(self):
        def time_out(request):
            raise httpx.ReadTimeout("model still running", request=request)

        for cleanup_ok in (True, False):
            with self.subTest(cleanup_ok=cleanup_ok):
                agent, client, requests = self.make_agent(
                    message=time_out,
                    end=lambda _: httpx.Response(200, json=cleanup_ok),
                )
                with self.assertRaisesRegex(AgentGenerationError, "timed out") as raised:
                    await agent.generate(_RESULT, _QUESTION)
                self.assertIsInstance(raised.exception.__cause__, httpx.ReadTimeout)
                self.assert_calls(requests, _SUCCESS[:-1] + [("POST", f"{_SESSION}/abort"), _SUCCESS[-1]])
                self.assertEqual([r.extensions["timeout"]["read"] for r in requests], [120, 120, 5, 5])
                if not cleanup_ok:
                    self.assertEqual(raised.exception.__notes__, [
                        "OpenCode did not confirm abort of the session.",
                        "OpenCode did not confirm delete of the session.",
                    ])
                self.assertFalse(client.is_closed)
                self.assertIs((await client.get("/check")).json(), cleanup_ok)

    async def test_generation_error_keeps_its_cause_when_deletion_also_fails(self):
        agent, _, requests = self.make_agent(
            message=lambda _: httpx.Response(500),
            end=lambda _: httpx.Response(503),
        )
        with self.assertRaisesRegex(AgentGenerationError, "request or JSON response failed") as raised:
            await agent.generate(_RESULT, _QUESTION)
        self.assertIsInstance(raised.exception.__cause__, httpx.HTTPStatusError)
        self.assertEqual(raised.exception.__cause__.response.status_code, 500)
        self.assertEqual(raised.exception.__notes__, ["OpenCode failed to delete the session."])
        self.assert_calls(requests, _SUCCESS)

    async def test_successful_answer_with_failed_cleanup_surfaces_cleanup_error(self):
        agent, client, requests = self.make_agent(end=lambda _: httpx.Response(200, json=False))
        with self.assertRaisesRegex(AgentGenerationError, "did not confirm delete"):
            await agent.generate(_RESULT, _QUESTION)
        self.assert_calls(requests, _SUCCESS)
        self.assertFalse(client.is_closed)

    async def test_repeated_cancellation_waits_for_abort_and_delete(self):
        generating = asyncio.Event()
        aborting = asyncio.Event()
        deleting = asyncio.Event()
        finish_abort = asyncio.Event()
        finish_delete = asyncio.Event()

        async def message(_request):
            generating.set()
            await asyncio.Event().wait()

        async def end(request):
            if request.method == "POST":
                aborting.set()
                await finish_abort.wait()
            else:
                deleting.set()
                await finish_delete.wait()
            return httpx.Response(200, json=False)

        agent, client, requests = self.make_agent(message=message, end=end)
        task = asyncio.create_task(agent.generate(_RESULT, _QUESTION))
        async with asyncio.timeout(2):
            await generating.wait()
            task.cancel("original cancellation")
            await aborting.wait()
            task.cancel("cancelled again during abort")
            await asyncio.sleep(0)
            self.assertFalse(task.done())
            finish_abort.set()
            await deleting.wait()
            task.cancel("cancelled again during delete")
            await asyncio.sleep(0)
            self.assertFalse(task.done())
            finish_delete.set()
            with self.assertRaisesRegex(asyncio.CancelledError, "original cancellation") as raised:
                await task

        self.assert_calls(requests, _SUCCESS[:-1] + [("POST", f"{_SESSION}/abort"), _SUCCESS[-1]])
        self.assertEqual(raised.exception.__notes__, [
            "OpenCode did not confirm abort of the session.",
            "OpenCode did not confirm delete of the session.",
        ])
        self.assertFalse(client.is_closed)

    async def test_anyio_cancellation_during_delete_is_delivered_after_cleanup(self):
        deleting = asyncio.Event()
        finish_delete = asyncio.Event()

        async def end(_request):
            deleting.set()
            await finish_delete.wait()
            return httpx.Response(200, json=True)

        agent, _, requests = self.make_agent(end=end)

        async def generate():
            with scope:
                await agent.generate(_RESULT, _QUESTION)
                self.fail("The answer must not be returned to a cancelled caller.")

        scope = CancelScope()
        task = asyncio.create_task(generate())
        async with asyncio.timeout(2):
            await deleting.wait()
            scope.cancel()
            await asyncio.sleep(0)
            self.assertFalse(task.done())
            finish_delete.set()
            await task

        self.assertTrue(scope.cancelled_caught)
        self.assert_calls(requests, _SUCCESS)

    async def test_abort_deadline_still_allows_delete(self):
        def time_out(request):
            raise httpx.ReadTimeout("model still running", request=request)

        async def end(request):
            if request.method == "POST":
                await asyncio.Event().wait()
            return httpx.Response(200, json=True)

        agent, _, requests = self.make_agent(message=time_out, end=end)
        with patch("viya_cron.windows_llm.opencode_agent.client._CLEANUP_TIMEOUT", 0.05):
            async with asyncio.timeout(2):
                with self.assertRaisesRegex(AgentGenerationError, "timed out") as raised:
                    await agent.generate(_RESULT, _QUESTION)
        self.assertEqual(raised.exception.__notes__, ["OpenCode failed to abort the session."])
        self.assert_calls(requests, _SUCCESS[:-1] + [("POST", f"{_SESSION}/abort"), _SUCCESS[-1]])
