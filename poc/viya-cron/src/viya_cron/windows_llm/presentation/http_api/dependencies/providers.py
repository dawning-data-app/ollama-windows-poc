"""FastAPI dependencies for OpenCode and MCP resources."""

import asyncio
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Annotated

import httpx
from fastapi import Depends, Request
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from viya_cron.windows_llm.agent import Agent
from viya_cron.windows_llm.opencode_agent import OpenCodeAgent
from viya_cron.windows_llm.opencode_agent.client import OpenCodeClient

from .config import (
    MCPClientConfig,
    OpenCodeClientConfig,
    get_mcp_client_config,
    get_opencode_client_config,
)


def get_http_client(request: Request) -> httpx.AsyncClient:
    client = getattr(request.app.state, "http_client", None)
    if client is None:
        raise RuntimeError("The OpenCode HTTP client is unavailable.")
    return client


def get_opencode_client(
    client: Annotated[httpx.AsyncClient, Depends(get_http_client)],
    config: Annotated[OpenCodeClientConfig, Depends(get_opencode_client_config)],
) -> OpenCodeClient:
    return OpenCodeClient(client=client, model=config.model)


def get_opencode_agent(
    client: Annotated[OpenCodeClient, Depends(get_opencode_client)],
) -> Agent:
    return OpenCodeAgent(client=client)


async def get_mcp_session(
    config: Annotated[MCPClientConfig, Depends(get_mcp_client_config)],
) -> AsyncIterator[ClientSession]:
    async with httpx.AsyncClient(
        headers={"Authorization": f"Bearer {config.token}"},
        timeout=config.timeout,
        trust_env=False,
    ) as transport:
        async with streamable_http_client(config.url, http_client=transport) as (
            reader, writer, _
        ):
            async with ClientSession(
                reader, writer, read_timeout_seconds=timedelta(seconds=config.timeout)
            ) as session:
                async with asyncio.timeout(config.timeout):
                    await session.initialize()
                yield session
