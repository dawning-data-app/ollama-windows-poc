"""Dispatch a question to its registered asynchronous answer service."""

from collections.abc import Awaitable, Callable, Mapping

from viya_cron.windows_llm.answer_pipeline import AnswerResult


class UnsupportedQuestionError(ValueError):
    """No answer service is registered for the question."""


class QuestionProcessor:
    def __init__(
        self,
        answers: Mapping[str, Callable[[], Awaitable[tuple[AnswerResult, str]]]],
    ) -> None:
        self._answers = dict(answers)

    async def run(self, question_id: str) -> tuple[AnswerResult, str]:
        answer = self._answers.get(question_id)
        if answer is None:
            raise UnsupportedQuestionError(question_id)
        return await answer()
