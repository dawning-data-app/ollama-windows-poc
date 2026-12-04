"""Configuration values supplied when constructing the HTTP application."""

import math
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from fastapi import Request


@dataclass(frozen=True)
class OpenCodeConfig:
    base_url: str
    model: str
    timeout: float = 120.0


@dataclass(frozen=True)
class MCPConfig:
    url: str
    token: str = field(repr=False)
    timeout: float = 5.0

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


def get_opencode_config(request: Request) -> OpenCodeConfig:
    config = getattr(request.app.state, "opencode_config", None)
    if config is None:
        raise RuntimeError("OpenCode configuration is unavailable.")
    return config


def get_mcp_config(request: Request) -> MCPConfig:
    config = getattr(request.app.state, "mcp_config", None)
    if config is None:
        raise RuntimeError("MCP configuration is unavailable.")
    return config
