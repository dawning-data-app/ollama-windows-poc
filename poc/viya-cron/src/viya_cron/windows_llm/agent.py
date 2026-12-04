"""Translate an existing pipeline result into an answer for the reader."""

from dataclasses import dataclass
from typing import Protocol

from viya_cron.windows_llm.answer_pipeline import AnswerResult


@dataclass(frozen=True)
class AgentContext:
    question_text: str


@dataclass(frozen=True)
class SystemPrompt:
    text: str


class Agent(Protocol):
    async def generate(self, result: AnswerResult, context: AgentContext) -> str:
        """Express the result and its uncertainty in natural Traditional Chinese."""
        ...
