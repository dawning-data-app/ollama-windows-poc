"""Validate the read-only CAS MCP service settings."""

from dataclasses import dataclass, field

TOKEN_ENV = "VIYA_CAS_MCP_TOKEN"


@dataclass(frozen=True, slots=True)
class MCPServerConfig:
    caslib: str
    token: str = field(repr=False)
    port: int

    def __post_init__(self) -> None:
        if not 1 <= self.port <= 65535:
            raise ValueError("Port must be between 1 and 65535.")
        if not self.caslib.strip():
            raise ValueError("CAS library name must contain nonblank characters.")
        token = self.token
        if not token or not token.isascii() or not token.isprintable() or any(char.isspace() for char in token):
            raise ValueError(f"{TOKEN_ENV} must contain a nonblank ASCII Bearer token without whitespace.")
