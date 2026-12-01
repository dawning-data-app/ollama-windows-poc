"""The session provider interface used by CAS consumers."""

from contextlib import AbstractContextManager
from typing import Protocol, TypeVar


ConnectionT = TypeVar("ConnectionT", covariant=True)


class ConnectionProvider(Protocol[ConnectionT]):
    def connect(self) -> AbstractContextManager[ConnectionT]:
        """Supply a session for the scope of a context manager."""
        ...
