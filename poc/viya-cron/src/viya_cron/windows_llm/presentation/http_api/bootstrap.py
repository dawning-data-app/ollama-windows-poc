"""Assemble the Windows LLM HTTP app from caller settings and the API token."""

import os

from fastapi import FastAPI

from . import create_app
from .dependencies.config import MCPClientConfig, OpenCodeClientConfig


def bootstrap_app(
    *,
    opencode_client_config: OpenCodeClientConfig,
    mcp_client_config: MCPClientConfig,
) -> FastAPI:
    return create_app(
        api_token=os.environ.get("VIYA_WINDOWS_LLM_API_TOKEN", ""),
        opencode_client_config=opencode_client_config,
        mcp_client_config=mcp_client_config,
    )
