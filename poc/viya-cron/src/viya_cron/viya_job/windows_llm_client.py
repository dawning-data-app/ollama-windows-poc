"""Send one Viya question to the Windows LLM HTTP endpoint."""

from dataclasses import dataclass
from enum import Enum

import httpx

from .config import WindowsLLMClientConfig


class AnswerState(str, Enum):
    ANSWERED = "Answered"
    NO_MATCH = "NoMatch"
    INDETERMINATE = "Indeterminate"
    FAILED = "Failed"

    __str__ = str.__str__


@dataclass(frozen=True)
class WindowsLLMAnswer:
    question_id: str
    conclusion: str
    answer_state: AnswerState


class WindowsLLMClientError(Exception):
    """The API returned an error or the caller could not obtain a valid answer."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class WindowsLLMClient:
    """Call the Windows LLM API using a caller-owned HTTP client."""

    def __init__(self, config: WindowsLLMClientConfig, *, http_client: httpx.Client) -> None:
        self._config = config
        self._http_client = http_client

    def answer(self, question_id: str) -> WindowsLLMAnswer:
        url = httpx.URL(self._config.base_url).copy_with(path="/v1/answers")
        # An explicit request keeps HTTPX's default client headers off the wire.
        request = httpx.Request(
            "POST",
            url,
            headers={"Authorization": f"Bearer {self._config.token}"},
            json={"question_id": question_id},
            extensions={"timeout": httpx.Timeout(self._config.timeout).as_dict()},
        )
        try:
            response = self._http_client.send(request, auth=None, follow_redirects=False)
        except httpx.TimeoutException:
            raise WindowsLLMClientError("Windows LLM request timed out.") from None
        except httpx.RequestError:
            raise WindowsLLMClientError("Windows LLM request failed before receiving an answer.") from None

        if response.status_code != 200:
            raise WindowsLLMClientError(
                f"Windows LLM returned HTTP {response.status_code}.",
                status_code=response.status_code,
            )

        invalid_answer = "Windows LLM returned an invalid answer."
        try:
            payload = response.json()
        except ValueError:
            raise WindowsLLMClientError(invalid_answer) from None
        if not isinstance(payload, dict) or payload.get("question_id") != question_id:
            raise WindowsLLMClientError(invalid_answer)
        conclusion = payload.get("conclusion")
        if not isinstance(conclusion, str) or not conclusion.strip():
            raise WindowsLLMClientError(invalid_answer)
        try:
            answer_state = AnswerState(payload.get("answer_state"))
        except ValueError:
            raise WindowsLLMClientError(invalid_answer) from None
        return WindowsLLMAnswer(question_id, conclusion, answer_state)
