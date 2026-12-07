"""Run one answer through the pinned OpenCode Server API."""

import asyncio
import json
import re

import httpx
from anyio import CancelScope
from anyio.lowlevel import checkpoint_if_cancelled
from pydantic import ValidationError

from .schema import AgentResponseSchema

_CLEANUP_TIMEOUT = 5.0
_REQUEST_FAILURE = "The OpenCode request or JSON response failed."


class _OpenCodeClientError(RuntimeError):
    """An OpenCode request, response, or session cleanup failed."""


class _OpenCodeRequestTimeout(_OpenCodeClientError):
    """The OpenCode request timed out."""


def parse_opencode_model(model: str) -> tuple[str, str]:
    error = "Use the configured Ollama model in ollama/<model> format."
    if not isinstance(model, str):
        raise ValueError(error)
    provider_id, _, model_id = model.partition("/")
    if provider_id != "ollama" or not model_id.strip():
        raise ValueError(error)
    return provider_id, model_id


class OpenCodeClient:
    def __init__(self, *, client: httpx.AsyncClient, model: str) -> None:
        provider_id, model_id = parse_opencode_model(model)
        self._client = client
        self._model = {"providerID": provider_id, "modelID": model_id}

    async def answer_once(
        self, *, title: str, agent: str, facts: dict[str, object]
    ) -> AgentResponseSchema:
        """Return a validated answer after OpenCode confirms session deletion."""
        try:
            session_id = await self._create_session(title=title)
        except (_OpenCodeClientError, asyncio.CancelledError) as exc:
            exc.add_note("OpenCode session cleanup skipped because no valid session ID was received.")
            raise

        try:
            answer = await self._send_message(session_id, agent=agent, facts=facts)
        except (Exception, asyncio.CancelledError) as exc:
            await self._finish_session(session_id, failure=exc)
            raise

        await self._finish_session(session_id)
        return answer

    async def _finish_session(self, session_id: str, *, failure: BaseException | None = None) -> None:
        abort = isinstance(failure, (_OpenCodeRequestTimeout, asyncio.CancelledError))
        cleanup = asyncio.create_task(self._cleanup_session(session_id, abort=abort))
        cancellation = None
        # FastAPI can cancel an AnyIO scope, while callers can also cancel this task directly.
        with CancelScope(shield=True):
            while not cleanup.done():
                try:
                    await asyncio.shield(cleanup)
                except asyncio.CancelledError as exc:
                    if cancellation is None:
                        cancellation = exc

        if failure is None and cancellation is None:
            try:
                await checkpoint_if_cancelled()
            except asyncio.CancelledError as exc:
                cancellation = exc

        errors = cleanup.result()
        primary = failure if failure is not None else cancellation
        if primary is not None:
            for error in errors:
                primary.add_note(str(error))
        if failure is None:
            if cancellation is not None:
                raise cancellation
            if errors:
                raise errors[0]

    async def _cleanup_session(self, session_id: str, *, abort: bool) -> list[_OpenCodeClientError]:
        path = f"/session/{session_id}"
        actions = [("DELETE", path, "delete")]
        if abort:
            actions.insert(0, ("POST", f"{path}/abort", "abort"))

        errors = []
        for method, endpoint, action in actions:
            try:
                await self._end_session(method, endpoint, action)
            except _OpenCodeClientError as exc:
                errors.append(exc)
        return errors

    async def _create_session(self, *, title: str) -> str:
        session = await self._request_json("POST", "/session", json={"title": title})
        session_id = session.get("id") if isinstance(session, dict) else None
        if not isinstance(session_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", session_id):
            raise _OpenCodeClientError("OpenCode returned an invalid session ID.")
        return session_id

    async def _send_message(
        self, session_id: str, *, agent: str, facts: dict[str, object]
    ) -> AgentResponseSchema:
        try:
            text = json.dumps(facts, ensure_ascii=False)
        except (TypeError, ValueError) as exc:
            raise _OpenCodeClientError(_REQUEST_FAILURE) from exc

        reply = await self._request_json(
            "POST",
            f"/session/{session_id}/message",
            json={
                "agent": agent,
                "model": self._model,
                "format": {"type": "json_schema", "schema": AgentResponseSchema.model_json_schema()},
                "parts": [{"type": "text", "text": text}],
            },
        )
        return self._structured_answer(reply, session_id, agent)

    async def _request_json(self, method: str, path: str, **kwargs) -> object:
        try:
            response = await self._client.request(method, path, follow_redirects=False, **kwargs)
            response.raise_for_status()
            return response.json()
        except httpx.TimeoutException as exc:
            raise _OpenCodeRequestTimeout("The OpenCode request timed out.") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise _OpenCodeClientError(_REQUEST_FAILURE) from exc

    async def _end_session(self, method: str, path: str, action: str) -> None:
        try:
            async with asyncio.timeout(_CLEANUP_TIMEOUT):
                ended = await self._request_json(method, path, timeout=_CLEANUP_TIMEOUT)
        except _OpenCodeClientError as exc:
            raise _OpenCodeClientError(f"OpenCode failed to {action} the session.") from exc.__cause__
        except (TimeoutError, RuntimeError) as exc:
            raise _OpenCodeClientError(f"OpenCode failed to {action} the session.") from exc
        if ended is not True:
            raise _OpenCodeClientError(f"OpenCode did not confirm {action} of the session.")

    def _structured_answer(self, reply: object, session_id: str, agent: str) -> AgentResponseSchema:
        if not isinstance(reply, dict):
            raise _OpenCodeClientError("OpenCode returned an invalid answer.")
        info, parts = reply.get("info"), reply.get("parts")
        if not isinstance(info, dict) or not isinstance(parts, list):
            raise _OpenCodeClientError("OpenCode returned invalid answer metadata or parts.")
        if (
            info.get("role") != "assistant"
            or info.get("sessionID") != session_id
            or info.get("agent") != agent
            or any(info.get(key) != value for key, value in self._model.items())
            or info.get("error") is not None
            or info.get("finish") == "length"
        ):
            raise _OpenCodeClientError("OpenCode returned an unexpected or incomplete assistant answer.")

        for part in parts:
            if not isinstance(part, dict) or not isinstance(part.get("type"), str):
                raise _OpenCodeClientError("OpenCode returned an invalid answer part.")
            if part["type"] == "tool" and part.get("tool") != "StructuredOutput":
                raise _OpenCodeClientError("OpenCode returned an unexpected tool call.")
            if part["type"] == "text" and not isinstance(part.get("text"), str):
                raise _OpenCodeClientError("OpenCode returned invalid answer text.")

        try:
            return AgentResponseSchema.model_validate(info.get("structured"))
        except ValidationError as exc:
            raise _OpenCodeClientError("OpenCode returned an invalid structured answer.") from exc
