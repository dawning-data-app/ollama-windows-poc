"""Assemble the Windows LLM HTTP app from caller settings and the API token."""

import os

from fastapi import FastAPI

from . import create_app
from .dependencies.config import MCPConfig, OpenCodeConfig


def bootstrap_app(
    *,
    opencode_config: OpenCodeConfig,
    mcp_config: MCPConfig,
) -> FastAPI:
    return create_app(
        api_token=os.environ.get("VIYA_WINDOWS_LLM_API_TOKEN", ""),
        opencode_config=opencode_config,
        mcp_config=mcp_config,
    )
