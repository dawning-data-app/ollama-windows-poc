"""Deliver a Viya Job batch as a new, independently verified CAS table."""

from pandas import DataFrame
import swat

from ..integration.connection.protocols import ConnectionProvider
from ..integration.table.batch_publish import PUBLISH_COLUMNS, BatchPublishError, publish_batch
from ..integration.table.gateway import CASTableOperationError
from .batch_runner import BatchWriteError, ResultRow


class CASBatchWriter:
    def __init__(
        self, provider: ConnectionProvider[swat.CAS], *, caslib: str, table_name: str,
    ) -> None:
        if not caslib.strip():
            raise ValueError("A CAS library is required")
        if not table_name or table_name != table_name.strip():
            raise ValueError("A CAS target table name without surrounding whitespace is required")
        self._provider = provider
        self._caslib = caslib
        self._table_name = table_name

    def write_batch(self, rows: tuple[ResultRow, ...]) -> None:
        batch = DataFrame(
            [
                (row.question_id, row.conclusion.rstrip(), row.answer_state, row.written_at.isoformat())
                for row in rows
            ],
            columns=PUBLISH_COLUMNS,
            dtype=object,
        )

        # SWAT uses a process-wide option. Run one synchronous publication at a time.
        retries = swat.get_option("cas.connection_retries")
        try:
            swat.set_option("cas.connection_retries", 1)
            publish_batch(self._provider, batch, caslib=self._caslib, table_name=self._table_name)
        except (ConnectionError, CASTableOperationError, BatchPublishError) as error:
            raise BatchWriteError("CAS batch publication could not be confirmed") from error
        finally:
            swat.set_option("cas.connection_retries", retries)
