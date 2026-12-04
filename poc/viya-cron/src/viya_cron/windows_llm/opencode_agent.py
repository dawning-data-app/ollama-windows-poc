"""Generate an answer through the pinned OpenCode Server API."""

import json
import re
from dataclasses import asdict

import httpx

from viya_cron.windows_llm.agent import Agent, AgentContext, SystemPrompt
from viya_cron.windows_llm.answer_pipeline import AnswerResult

_AGENT_NAME = "viya-cron-answer"
_CLEANUP_TIMEOUT = 5.0
_SYSTEM_PROMPT = SystemPrompt(
    "用臺灣繁體中文直接轉述 JSON 的 answer、status 與 reason。保留原有專名、日期及數字。"
    "題文是背景，answer 是已算好的答案。只輸出最後答案。"
    "有 ranges 時，逐一列出已給定的未涵蓋區間及 total_days，結尾只寫「這些日期的可租性仍無法確認。」"
    "有 coverage_start 與 coverage_end 時，說明已知涵蓋期間，以及超出期間的租用紀錄與可租性皆無法判定。"
    "只有 reason 有值時才交代對應原因。省略未提供的事實、缺漏欄位、推測、額外解釋與 JSON 欄位名稱。"
)


class AgentGenerationError(RuntimeError):
    """The attempt ended without a usable, cleaned-up OpenCode answer."""


class OpenCodeAgent(Agent):
    def __init__(self, *, client: httpx.Client, model: str) -> None:
        provider_id, _, model_id = model.partition("/")
        if provider_id != "ollama" or not model_id.strip():
            raise ValueError("Use the configured Ollama model in ollama/<model> format.")
        self._client = client
        self._model = {"providerID": provider_id, "modelID": model_id}

    def generate(self, result: AnswerResult, context: AgentContext) -> str:
        session_path = None
        failure = None
        try:
            session = self._request_json("POST", "/session", json={"title": "Viya Cron answer"})
            session_id = session.get("id") if isinstance(session, dict) else None
            if not isinstance(session_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", session_id):
                raise AgentGenerationError("OpenCode returned an invalid session ID.")
            session_path = f"/session/{session_id}"

            facts = {
                "question_text": context.question_text,
                "question_id": result.question_id,
                "status": result.status.value,
                "answer": (
                    asdict(result.answer, dict_factory=_without_row_ids)
                    if result.answer is not None
                    else None
                ),
                "reason": result.reason.value if result.reason is not None else None,
            }
            reply = self._request_json(
                "POST",
                f"{session_path}/message",
                json={
                    "agent": _AGENT_NAME,
                    "model": self._model,
                    "system": _SYSTEM_PROMPT.text,
                    "parts": [{"type": "text", "text": json.dumps(facts, ensure_ascii=False)}],
                },
            )
            return self._answer_text(reply, session_id)
        except AgentGenerationError as exc:
            failure = exc
            raise
        except (httpx.HTTPError, ValueError) as exc:
            if isinstance(exc, httpx.TimeoutException):
                failure = AgentGenerationError("The OpenCode request timed out.")
                if session_path is not None:
                    try:
                        self._end_session("POST", f"{session_path}/abort", "abort")
                    except AgentGenerationError as abort_error:
                        failure.add_note(str(abort_error))
            else:
                failure = AgentGenerationError("The OpenCode request or JSON response failed.")
            raise failure from exc
        finally:
            if session_path is not None:
                try:
                    self._end_session("DELETE", session_path, "delete")
                except AgentGenerationError as cleanup_error:
                    if failure is None:
                        raise
                    failure.add_note(str(cleanup_error))

    def _request_json(self, method: str, path: str, **kwargs) -> object:
        response = self._client.request(method, path, follow_redirects=False, **kwargs)
        response.raise_for_status()
        return response.json()

    def _end_session(self, method: str, path: str, action: str) -> None:
        try:
            ended = self._request_json(method, path, timeout=_CLEANUP_TIMEOUT)
        except (httpx.HTTPError, ValueError) as exc:
            raise AgentGenerationError(f"OpenCode failed to {action} the session.") from exc
        if ended is not True:
            raise AgentGenerationError(f"OpenCode did not confirm {action} of the session.")

    def _answer_text(self, reply: object, session_id: str) -> str:
        if not isinstance(reply, dict):
            raise AgentGenerationError("OpenCode returned an invalid answer.")
        info, parts = reply.get("info"), reply.get("parts")
        if not isinstance(info, dict) or not isinstance(parts, list):
            raise AgentGenerationError("OpenCode returned invalid answer metadata or parts.")
        if (
            info.get("role") != "assistant"
            or info.get("sessionID") != session_id
            or info.get("agent") != _AGENT_NAME
            or any(info.get(key) != value for key, value in self._model.items())
            or info.get("error") is not None
            or info.get("finish") == "length"
        ):
            raise AgentGenerationError("OpenCode returned an unexpected or incomplete assistant answer.")

        text_parts: list[str] = []
        for part in parts:
            if not isinstance(part, dict) or not isinstance(part.get("type"), str):
                raise AgentGenerationError("OpenCode returned an invalid answer part.")
            if part["type"] == "tool":
                raise AgentGenerationError("OpenCode returned an unexpected tool call.")
            if part["type"] == "text":
                text = part.get("text")
                if not isinstance(text, str):
                    raise AgentGenerationError("OpenCode returned invalid answer text.")
                if text.strip():
                    text_parts.append(text)

        if not text_parts:
            raise AgentGenerationError("OpenCode returned no answer text.")
        return "\n".join(text_parts).strip()


def _without_row_ids(fields: list[tuple[str, object]]) -> dict[str, object]:
    """Keep row identifiers with the caller alongside the rest of the provenance."""
    return {key: value for key, value in fields if key != "row_id"}
