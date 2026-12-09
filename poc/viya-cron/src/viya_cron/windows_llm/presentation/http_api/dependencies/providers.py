"""FastAPI dependencies for OpenCode and MCP resources."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from functools import partial
from typing import Annotated

import httpx
from fastapi import Depends, Request
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from viya_cron.windows_llm.agent import Agent
from viya_cron.windows_llm.answer_pipeline import QuestionId
from viya_cron.windows_llm.async_mcp_table_probe import AsyncMCPTableProbe
from viya_cron.windows_llm.opencode_agent import OpenCodeAgent
from viya_cron.windows_llm.opencode_agent.client import OpenCodeClient
from viya_cron.windows_llm.question_processor import QuestionProcessor
from viya_cron.windows_llm.questions.arena_month_answer import ArenaMonthAnswerService
from viya_cron.windows_llm.questions.q1.async_answer import Q1AnswerService
from viya_cron.windows_llm.questions.q2.handler import Q2Handler
from viya_cron.windows_llm.questions.q3.handler import Q3Handler
from viya_cron.windows_llm.questions.q4.handler import Q4Handler
from viya_cron.windows_llm.questions.q5.handler import Q5Handler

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


@asynccontextmanager
async def open_mcp_session(config: MCPClientConfig) -> AsyncIterator[ClientSession]:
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


async def get_mcp_session(
    config: Annotated[MCPClientConfig, Depends(get_mcp_client_config)],
) -> AsyncIterator[ClientSession]:
    async with open_mcp_session(config) as session:
        yield session


def get_question_processor(
    config: Annotated[MCPClientConfig, Depends(get_mcp_client_config)],
    agent: Annotated[Agent, Depends(get_opencode_agent)],
) -> QuestionProcessor:
    probe = AsyncMCPTableProbe(open_session=partial(open_mcp_session, config), timeout=config.timeout)
    q1 = Q1AnswerService(probe, agent)
    monthly = ArenaMonthAnswerService(probe, agent)
    return QuestionProcessor({
        QuestionId.Q1.value: q1.answer,
        QuestionId.Q2.value: partial(monthly.answer, Q2Handler),
        QuestionId.Q3.value: partial(monthly.answer, Q3Handler),
        QuestionId.Q4.value: partial(monthly.answer, Q4Handler),
        QuestionId.Q5.value: partial(monthly.answer, Q5Handler),
        QuestionId.Q6.value: monthly.answer_coverage,
    })
