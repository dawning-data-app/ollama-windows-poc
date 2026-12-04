"""Request validation, dispatch, and responses for the answer endpoint."""

from dataclasses import dataclass
from typing import Annotated, Literal, Protocol

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict


ANSWERS_PATH = "/v1/answers"
router = APIRouter()


@dataclass(frozen=True)
class QuestionConclusion:
    question_id: str
    conclusion: str


class QuestionProcessor(Protocol):
    def run(self, question_id: str) -> QuestionConclusion:
        """Return a natural-language conclusion in Traditional Chinese."""
        ...


class _QuestionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_id: Literal["Q1"]


class _ErrorResponse(BaseModel):
    detail: str


def get_question_processor() -> QuestionProcessor | None:
    """Provide the processor when application wiring is available."""
    return None


@router.post(
    ANSWERS_PATH,
    responses={
        401: {"model": _ErrorResponse},
        422: {"model": _ErrorResponse},
        500: {"model": _ErrorResponse},
    },
)
def answer(
    request: _QuestionRequest,
    processor: Annotated[QuestionProcessor | None, Depends(get_question_processor)],
) -> QuestionConclusion:
    if processor is None:
        raise HTTPException(status_code=500, detail="internal_error")
    try:
        result = processor.run(request.question_id)
    except Exception:
        raise HTTPException(status_code=500, detail="internal_error") from None
    if (
        not isinstance(result, QuestionConclusion)
        or result.question_id != request.question_id
        or not isinstance(result.conclusion, str)
        or not result.conclusion.strip()
    ):
        raise HTTPException(status_code=500, detail="internal_error")
    return result
