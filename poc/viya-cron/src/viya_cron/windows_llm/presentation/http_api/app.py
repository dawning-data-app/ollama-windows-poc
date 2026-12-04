"""Assemble the Windows LLM HTTP app and own its shared resources."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .dependencies.config import MCPClientConfig, OpenCodeClientConfig
from .middleware import create_bearer_middleware
from .router import ANSWERS_PATH, router


def create_app(
    *,
    api_token: str,
    opencode_client_config: OpenCodeClientConfig,
    mcp_client_config: MCPClientConfig,
) -> FastAPI:
    if not isinstance(api_token, str) or not api_token.strip():
        raise ValueError("api_token must contain a nonblank Bearer token.")
    if not isinstance(opencode_client_config, OpenCodeClientConfig):
        raise TypeError("opencode_client_config must be an OpenCodeClientConfig.")
    if not isinstance(mcp_client_config, MCPClientConfig):
        raise TypeError("mcp_client_config must be an MCPClientConfig.")
    expected_token = api_token.encode("utf-8")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        client = httpx.AsyncClient(
            base_url=opencode_client_config.base_url,
            timeout=opencode_client_config.timeout,
            trust_env=False,
        )
        app.state.http_client = client
        try:
            yield
        finally:
            app.state.http_client = None
            await client.aclose()

    app = FastAPI(title="Windows LLM Question API", lifespan=lifespan)
    app.state.opencode_client_config = opencode_client_config
    app.state.mcp_client_config = mcp_client_config
    app.state.http_client = None

    app.middleware("http")(create_bearer_middleware(ANSWERS_PATH, expected_token))

    @app.exception_handler(RequestValidationError)
    async def invalid_request(
        _request: Request, _error: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse({"detail": "invalid_request"}, status_code=422)

    app.include_router(router)
    return app
