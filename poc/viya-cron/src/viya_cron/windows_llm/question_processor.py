"""Dispatch a question to its registered asynchronous answer service."""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass

from viya_cron.windows_llm.answer_pipeline import AnswerResult


@dataclass(frozen=True)
class QuestionAnswer:
    """The structured decision and the conclusion sent to the caller."""

    result: AnswerResult
    conclusion: str


class UnsupportedQuestionError(ValueError):
    """No answer service is registered for the question."""


class QuestionProcessor:
    def __init__(
        self,
        answers: Mapping[str, Callable[[], Awaitable[QuestionAnswer]]],
    ) -> None:
        self._answers = dict(answers)

    async def run(self, question_id: str) -> QuestionAnswer:
        answer = self._answers.get(question_id)
        if answer is None:
            raise UnsupportedQuestionError(question_id)
        return await answer()
