"""Outbound client settings supplied to the HTTP application."""

import math
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from fastapi import Request

from viya_cron.windows_llm.opencode_agent.client import parse_opencode_model


@dataclass(frozen=True)
class OpenCodeClientConfig:
    base_url: str
    model: str
    timeout: float = 120.0

    def __post_init__(self) -> None:
        url_error = "OpenCode base_url must be an absolute HTTP(S) URL with a host."
        if not isinstance(self.base_url, str) or any(char.isspace() for char in self.base_url):
            raise ValueError(url_error)
        try:
            url = urlsplit(self.base_url)
            port = url.port
        except ValueError:
            raise ValueError(url_error) from None
        if url.scheme not in {"http", "https"} or not url.hostname or port == 0:
            raise ValueError(url_error)

        timeout_error = "OpenCode timeout must be positive and finite."
        try:
            valid_timeout = math.isfinite(self.timeout) and self.timeout > 0
        except (TypeError, OverflowError):
            raise ValueError(timeout_error) from None
        if not valid_timeout:
            raise ValueError(timeout_error)

        parse_opencode_model(self.model)


@dataclass(frozen=True)
class MCPClientConfig:
    url: str
    token: str = field(repr=False)
    timeout: float = 5.0
    caslib: str | None = field(default=None, kw_only=True)

    def __post_init__(self) -> None:
        url_error = "MCP URL must be http://127.0.0.1:<port>/mcp."
        try:
            port = urlsplit(self.url).port
        except ValueError:
            raise ValueError(url_error) from None
        if port is None or port == 0 or self.url != f"http://127.0.0.1:{port}/mcp":
            raise ValueError(url_error)
        if (
            not self.token
            or not self.token.isascii()
            or not self.token.isprintable()
            or any(char.isspace() for char in self.token)
        ):
            raise ValueError("MCP Bearer token must be nonblank ASCII without whitespace.")
        if not math.isfinite(self.timeout) or self.timeout <= 0:
            raise ValueError("MCP timeout must be positive and finite.")
        if self.caslib is not None and (
            not isinstance(self.caslib, str) or not self.caslib.strip()
        ):
            raise ValueError("MCP CAS library must be a nonblank string.")


def get_opencode_client_config(request: Request) -> OpenCodeClientConfig:
    return request.app.state.opencode_client_config


def get_mcp_client_config(request: Request) -> MCPClientConfig:
    return request.app.state.mcp_client_config
