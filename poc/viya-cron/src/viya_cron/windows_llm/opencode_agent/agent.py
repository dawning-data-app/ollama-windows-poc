"""Turn a Viya Cron result into a cleaned-up OpenCode answer."""

import json
from dataclasses import asdict

import httpx

from viya_cron.windows_llm.agent import Agent, AgentContext, SystemPrompt
from viya_cron.windows_llm.answer_pipeline import AnswerResult

from .client import OpenCodeClient, _OpenCodeClientError

_AGENT_NAME = "viya-cron-answer"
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
        self._client = OpenCodeClient(client=client, model=model)

    def generate(self, result: AnswerResult, context: AgentContext) -> str:
        session_id = None
        failure = None
        try:
            session_id = self._client.create_session(title="Viya Cron answer")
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
            return self._client.send_message(
                session_id,
                agent=_AGENT_NAME,
                system=_SYSTEM_PROMPT.text,
                text=json.dumps(facts, ensure_ascii=False),
            )
        except _OpenCodeClientError as exc:
            failure = AgentGenerationError(str(exc))
            raise failure from exc.__cause__
        except (httpx.HTTPError, ValueError) as exc:
            if isinstance(exc, httpx.TimeoutException):
                failure = AgentGenerationError("The OpenCode request timed out.")
                if session_id is not None:
                    try:
                        self._client.abort_session(session_id)
                    except _OpenCodeClientError as abort_error:
                        failure.add_note(str(abort_error))
            else:
                failure = AgentGenerationError("The OpenCode request or JSON response failed.")
            raise failure from exc
        finally:
            if session_id is not None:
                try:
                    self._client.delete_session(session_id)
                except _OpenCodeClientError as cleanup_error:
                    if failure is None:
                        raise AgentGenerationError(str(cleanup_error)) from cleanup_error.__cause__
                    failure.add_note(str(cleanup_error))


def _without_row_ids(fields: list[tuple[str, object]]) -> dict[str, object]:
    """Keep row identifiers with the caller alongside the rest of the provenance."""
    return {key: value for key, value in fields if key != "row_id"}
