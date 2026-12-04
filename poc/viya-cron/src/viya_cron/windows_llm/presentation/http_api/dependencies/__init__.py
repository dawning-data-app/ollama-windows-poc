"""Resource dependencies and configuration values for the Windows LLM HTTP API."""

from .config import (
    MCPClientConfig,
    OpenCodeClientConfig,
    get_mcp_client_config,
    get_opencode_client_config,
)
from .providers import get_http_client, get_mcp_session, get_opencode_agent, get_opencode_client

__all__ = [
    "MCPClientConfig",
    "OpenCodeClientConfig",
    "get_http_client",
    "get_mcp_client_config",
    "get_mcp_session",
    "get_opencode_agent",
    "get_opencode_client",
    "get_opencode_client_config",
]
