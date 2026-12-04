"""Connection settings for the Viya caller of the Windows LLM API."""

import math
from dataclasses import dataclass, field

import httpx


@dataclass(frozen=True)
class WindowsLLMClientConfig:
    base_url: str
    token: str = field(repr=False)
    timeout: float = 30.0

    def __post_init__(self) -> None:
        url_error = "Windows LLM base_url must be an absolute HTTP(S) origin."
        if (
            not isinstance(self.base_url, str)
            or any(char.isspace() for char in self.base_url)
            or "#" in self.base_url
        ):
            raise ValueError(url_error)
        try:
            url = httpx.URL(self.base_url)
        except httpx.InvalidURL:
            raise ValueError(url_error) from None
        if (
            url.scheme not in {"http", "https"}
            or not url.host
            or url.userinfo
            or url.raw_path != b"/"
            or (url.port is not None and not 1 <= url.port <= 65535)
        ):
            raise ValueError(url_error)

        if (
            not isinstance(self.token, str)
            or not self.token
            or not self.token.isascii()
            or not self.token.isprintable()
            or any(char.isspace() for char in self.token)
        ):
            raise ValueError("Windows LLM Bearer token must be nonblank ASCII without whitespace.")

        timeout_error = "Windows LLM timeout must be positive and finite."
        try:
            valid_timeout = math.isfinite(self.timeout) and self.timeout > 0
        except (TypeError, OverflowError):
            raise ValueError(timeout_error) from None
        if not valid_timeout:
            raise ValueError(timeout_error)
