"""Request validation, dispatch, and responses for the answer endpoint."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from viya_cron.windows_llm.answer_pipeline import AnswerStatus
from viya_cron.windows_llm.question_processor import QuestionProcessor, UnsupportedQuestionError

from .dependencies.providers import get_question_processor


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

    question_id: str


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
    processor: Annotated[QuestionProcessor, Depends(get_question_processor)],
) -> QuestionConclusion:
    try:
        question_answer = await processor.run(request.question_id)
        result = question_answer.result
        conclusion = question_answer.conclusion
        if (
            result.question_id != request.question_id
            or not isinstance(conclusion, str)
            or not conclusion.strip()
        ):
            raise ValueError("The processor returned an invalid answer.")
        return QuestionConclusion(
            question_id=request.question_id,
            conclusion=conclusion,
            answer_state=result.status.value,
        )
    except UnsupportedQuestionError:
        raise HTTPException(status_code=422, detail="invalid_request") from None
    except Exception:
        raise HTTPException(status_code=500, detail="internal_error") from None
