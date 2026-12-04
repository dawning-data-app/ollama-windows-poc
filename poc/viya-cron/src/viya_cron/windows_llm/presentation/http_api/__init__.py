"""Synchronous HTTP contract for the Windows LLM question processor."""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from hmac import compare_digest
from typing import Annotated, Literal, Protocol

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict

from .dependencies.config import MCPConfig, OpenCodeConfig


_ANSWERS_PATH = "/v1/answers"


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


def create_app(
    *,
    api_token: str,
    opencode_config: OpenCodeConfig,
    mcp_config: MCPConfig,
) -> FastAPI:
    if not isinstance(api_token, str) or not api_token.strip():
        raise ValueError("api_token must contain a nonblank Bearer token.")
    if not isinstance(opencode_config, OpenCodeConfig):
        raise TypeError("opencode_config must be an OpenCodeConfig.")
    if not isinstance(mcp_config, MCPConfig):
        raise TypeError("mcp_config must be an MCPConfig.")
    expected_token = api_token.encode("utf-8")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        client = httpx.AsyncClient(
            base_url=opencode_config.base_url,
            timeout=opencode_config.timeout,
            trust_env=False,
        )
        app.state.http_client = client
        try:
            yield
        finally:
            app.state.http_client = None
            await client.aclose()

    app = FastAPI(title="Windows LLM Question API", lifespan=lifespan)
    app.state.opencode_config = opencode_config
    app.state.mcp_config = mcp_config
    app.state.http_client = None

    @app.middleware("http")
    async def authenticate_answer_request(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if request.method == "POST" and request.url.path == _ANSWERS_PATH:
            scheme, _, credentials = request.headers.get("Authorization", "").partition(" ")
            if scheme.lower() != "bearer" or not compare_digest(
                credentials.encode("utf-8"), expected_token
            ):
                return JSONResponse(
                    {"detail": "unauthorized"},
                    status_code=401,
                    headers={"WWW-Authenticate": "Bearer"},
                )
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(
        _request: Request, _error: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse({"detail": "invalid_request"}, status_code=422)

    @app.post(
        _ANSWERS_PATH,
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

    return app
