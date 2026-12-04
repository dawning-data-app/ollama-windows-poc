"""Authenticate answer requests before the router parses their body."""

from collections.abc import Awaitable, Callable
from hmac import compare_digest

from fastapi import Request
from fastapi.responses import JSONResponse, Response


def create_bearer_middleware(
    path: str, expected_token: bytes
) -> Callable[[Request, Callable[[Request], Awaitable[Response]]], Awaitable[Response]]:
    async def authenticate_answer_request(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if request.method == "POST" and request.url.path == path:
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

    return authenticate_answer_request
