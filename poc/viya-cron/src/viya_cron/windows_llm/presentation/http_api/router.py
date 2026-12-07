"""Request validation, dispatch, and responses for the answer endpoint."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from viya_cron.windows_llm.answer_pipeline import AnswerStatus
from viya_cron.windows_llm.questions.q1.async_answer import Q1AnswerService

from .dependencies.providers import get_q1_answer_service


ANSWERS_PATH = "/v1/answers"
router = APIRouter()


class QuestionConclusion(BaseModel):
    question_id: str
    conclusion: str
    answer_state: Literal[
        AnswerStatus.ANSWERED, AnswerStatus.NO_MATCH, AnswerStatus.INDETERMINATE
    ]


class _QuestionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_id: Literal["Q1"]


class _ErrorResponse(BaseModel):
    detail: str


@router.post(
    ANSWERS_PATH,
    responses={
        401: {"model": _ErrorResponse},
        422: {"model": _ErrorResponse},
        500: {"model": _ErrorResponse},
    },
)
async def answer(
    request: _QuestionRequest,
    service: Annotated[Q1AnswerService, Depends(get_q1_answer_service)],
) -> QuestionConclusion:
    try:
        result, conclusion = await service.answer()
        if not isinstance(conclusion, str) or not conclusion.strip():
            raise ValueError("OpenCode returned no usable conclusion.")
        return QuestionConclusion(
            question_id=request.question_id,
            conclusion=conclusion,
            answer_state=result.status.value,
        )
    except Exception:
        raise HTTPException(status_code=500, detail="internal_error") from None
