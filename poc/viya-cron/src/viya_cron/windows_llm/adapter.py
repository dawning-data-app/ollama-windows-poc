"""Read a single CAS table through the caller's table reader."""

from pandas import DataFrame

from viya_cron.integration.table.protocols import Reader


class Adapter:
    def __init__(self, reader: Reader) -> None:
        self._reader = reader

    def fetch(self, name: str, *, caslib: str) -> DataFrame:
        """Return the full table using the caller's CAS session."""
        return self._reader.read(name, caslib=caslib)
