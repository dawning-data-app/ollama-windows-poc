"""Assemble the read-only CAS MCP service dependencies."""

from dataclasses import dataclass
from hmac import compare_digest

from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.settings import AuthSettings
from swat import CAS

from viya_cron.integration.connection.protocols import ConnectionProvider
from viya_cron.windows_llm.searcher import Searcher

from .config import MCPServerConfig

HOST = "127.0.0.1"
_SCOPE = "viya-cas:read"


class _BearerVerifier(TokenVerifier):
    def __init__(self, token: str) -> None:
        self._token = token.encode("utf-8")

    async def verify_token(self, token: str) -> AccessToken | None:
        if compare_digest(self._token, token.encode("utf-8")):
            return AccessToken(token=token, client_id="viya-cron-mcp", scopes=[_SCOPE])
        return None


@dataclass(frozen=True, slots=True)
class MCPServerContainer:
    config: MCPServerConfig
    provider: ConnectionProvider[CAS]
    searcher: Searcher
    token_verifier: TokenVerifier
    auth: AuthSettings


def build_container(
    config: MCPServerConfig, provider: ConnectionProvider[CAS]
) -> MCPServerContainer:
    """Assemble dependencies before any CAS session or HTTP lifespan starts."""
    return MCPServerContainer(
        config=config,
        provider=provider,
        searcher=Searcher(columns=config.search_columns),
        token_verifier=_BearerVerifier(config.token),
        auth=AuthSettings(
            issuer_url=f"http://{HOST}:{config.port}",
            resource_server_url=None,
            required_scopes=[_SCOPE],
        ),
    )
