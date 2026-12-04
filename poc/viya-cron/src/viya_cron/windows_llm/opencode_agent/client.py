"""Call the pinned OpenCode Server API and validate its responses."""

import json
import re

import httpx

_CLEANUP_TIMEOUT = 5.0
_REQUEST_FAILURE = "The OpenCode request or JSON response failed."


class _OpenCodeClientError(RuntimeError):
    """An OpenCode request, response, or session cleanup failed."""


class _OpenCodeRequestTimeout(_OpenCodeClientError):
    """The OpenCode request timed out."""


class OpenCodeClient:
    def __init__(self, *, client: httpx.Client, model: str) -> None:
        provider_id, _, model_id = model.partition("/")
        if provider_id != "ollama" or not model_id.strip():
            raise ValueError("Use the configured Ollama model in ollama/<model> format.")
        self._client = client
        self._model = {"providerID": provider_id, "modelID": model_id}

    def create_session(self, *, title: str) -> str:
        session = self._request_json("POST", "/session", json={"title": title})
        session_id = session.get("id") if isinstance(session, dict) else None
        if not isinstance(session_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", session_id):
            raise _OpenCodeClientError("OpenCode returned an invalid session ID.")
        return session_id

    def send_message(
        self, session_id: str, *, agent: str, system: str, facts: dict[str, object]
    ) -> str:
        try:
            text = json.dumps(facts, ensure_ascii=False)
        except (TypeError, ValueError) as exc:
            raise _OpenCodeClientError(_REQUEST_FAILURE) from exc

        reply = self._request_json(
            "POST",
            f"/session/{session_id}/message",
            json={
                "agent": agent,
                "model": self._model,
                "system": system,
                "parts": [{"type": "text", "text": text}],
            },
        )
        return self._answer_text(reply, session_id, agent)

    def abort_session(self, session_id: str) -> None:
        self._end_session("POST", f"/session/{session_id}/abort", "abort")

    def delete_session(self, session_id: str) -> None:
        self._end_session("DELETE", f"/session/{session_id}", "delete")

    def _request_json(self, method: str, path: str, **kwargs) -> object:
        try:
            response = self._client.request(method, path, follow_redirects=False, **kwargs)
            response.raise_for_status()
            return response.json()
        except httpx.TimeoutException as exc:
            raise _OpenCodeRequestTimeout("The OpenCode request timed out.") from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise _OpenCodeClientError(_REQUEST_FAILURE) from exc

    def _end_session(self, method: str, path: str, action: str) -> None:
        try:
            ended = self._request_json(method, path, timeout=_CLEANUP_TIMEOUT)
        except _OpenCodeClientError as exc:
            raise _OpenCodeClientError(f"OpenCode failed to {action} the session.") from exc.__cause__
        if ended is not True:
            raise _OpenCodeClientError(f"OpenCode did not confirm {action} of the session.")

    def _answer_text(self, reply: object, session_id: str, agent: str) -> str:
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

        text_parts: list[str] = []
        for part in parts:
            if not isinstance(part, dict) or not isinstance(part.get("type"), str):
                raise _OpenCodeClientError("OpenCode returned an invalid answer part.")
            if part["type"] == "tool":
                raise _OpenCodeClientError("OpenCode returned an unexpected tool call.")
            if part["type"] == "text":
                text = part.get("text")
                if not isinstance(text, str):
                    raise _OpenCodeClientError("OpenCode returned invalid answer text.")
                if text.strip():
                    text_parts.append(text)

        if not text_parts:
            raise _OpenCodeClientError("OpenCode returned no answer text.")
        return "\n".join(text_parts).strip()
