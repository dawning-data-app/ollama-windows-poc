"""Turn a Viya Cron result into a cleaned-up OpenCode answer."""

from dataclasses import asdict

from viya_cron.windows_llm.agent import Agent, AgentContext
from viya_cron.windows_llm.answer_pipeline import AnswerResult

from .client import OpenCodeClient, _OpenCodeClientError

_AGENT_NAME = "viya-cron-answer"


class AgentGenerationError(RuntimeError):
    """The attempt ended without a usable, cleaned-up OpenCode answer."""


class OpenCodeAgent(Agent):
    def __init__(self, *, client: OpenCodeClient) -> None:
        self._client = client

    async def generate(self, result: AnswerResult, context: AgentContext) -> str:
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
        try:
            response = await self._client.answer_once(
                title="Viya Cron answer",
                agent=_AGENT_NAME,
                facts=facts,
            )
        except _OpenCodeClientError as exc:
            failure = AgentGenerationError(str(exc))
            for note in getattr(exc, "__notes__", ()):
                failure.add_note(note)
            raise failure from exc.__cause__

        if response.answer is None:
            raise AgentGenerationError("The OpenCode agent reported no answer.")
        return response.answer.strip()


def _without_row_ids(fields: list[tuple[str, object]]) -> dict[str, object]:
    """Keep row identifiers with the caller alongside the rest of the provenance."""
    return {key: value for key, value in fields if key != "row_id"}
