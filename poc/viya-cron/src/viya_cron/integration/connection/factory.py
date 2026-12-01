"""Assemble a provider for password-authenticated CAS sessions."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Generic, Protocol, TypeVar
from urllib.parse import urlsplit

from ..config.models import Config
from .protocols import ConnectionProvider


class _SessionEndResult(Protocol):
    @property
    def severity(self) -> int: ...


class _CASSession(Protocol):
    def retrieve(
        self, action: str, /, *, _messagelevel: str, _apptag: str
    ) -> _SessionEndResult: ...

    def close(self) -> None: ...


ConnectionT = TypeVar("ConnectionT", bound=_CASSession)
_ConnectionT_co = TypeVar("_ConnectionT_co", bound=_CASSession, covariant=True)


class _CASConstructor(Protocol[_ConnectionT_co]):
    def __call__(
        self,
        hostname: str,
        /,
        *,
        port: int | None,
        username: str,
        password: str,
        protocol: str,
        path: str,
        ssl_ca_list: str,
    ) -> _ConnectionT_co: ...


class Factory(Generic[ConnectionT]):
    def __init__(
        self, cas_constructor: _CASConstructor[ConnectionT], *, input_root: str | Path
    ) -> None:
        self._cas_constructor = cas_constructor
        self._input_root = Path(input_root).absolute()

    def create(self, config: Config, password: str) -> ConnectionProvider[ConnectionT]:
        """Bind validated settings to a provider that opens sessions on demand."""
        if not password or password.startswith("authinfo={"):
            raise ValueError("Invalid CAS password input")

        # SWAT expands commas in its hostname argument into candidate URLs.
        endpoint = urlsplit(config.cas_url)
        hostname = endpoint.hostname
        if hostname is None:
            raise ValueError("Invalid CAS endpoint")
        port = endpoint.port
        path = endpoint.path
        ca_file = str(self._input_root / config.ca_path)

        def open_session() -> ConnectionT:
            return self._cas_constructor(
                hostname,
                port=port,
                username=config.username,
                password=password,
                protocol="https",
                path=path,
                ssl_ca_list=ca_file,
            )

        return _CASConnectionProvider(open_session)


class _CASConnectionProvider(ConnectionProvider[ConnectionT]):
    def __init__(self, open_session: Callable[[], ConnectionT]) -> None:
        self._open_session = open_session

    @contextmanager
    def connect(self) -> Iterator[ConnectionT]:
        try:
            connection = self._open_session()
        except Exception:
            raise ConnectionError("Unable to establish CAS session") from None

        body_error: BaseException | None = None
        try:
            yield connection
        except BaseException as error:
            body_error = error
            raise
        finally:
            if not self._end_and_close(connection):
                message = "Unable to clean up CAS session"
                if body_error is None:
                    raise ConnectionError(message)
                body_error.add_note(message)

    @staticmethod
    def _end_and_close(connection: _CASSession) -> bool:
        try:
            ended = connection.retrieve(
                "session.endsession", _messagelevel="error", _apptag="UI"
            ).severity == 0
        except Exception:
            ended = False
        finally:
            try:
                connection.close()
            except Exception:
                ended = False
        return ended
