"""Table operations using a CAS session managed by the caller."""

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
import re
from typing import Literal

from pandas import DataFrame, concat
from swat import CAS, get_option
from swat.cas.connection import RETRY_ACTION_CODE, SESSION_ABORTED_CODE
from swat.cas.response import CASResponse
from swat.cas.results import CASResults
from swat.exceptions import SWATCASActionError, SWATError

from .protocols import Promoter, Reader, Writer


# CAS fetch uses one-based row bounds, as in SWAT's full-table fetch.
_MAX_FETCH_ROW = 2**63 - 2
_FETCH_KEY = re.compile(r"Fetch([0-9]*)")


@dataclass(frozen=True)
class FetchTable:
    caslib: str
    name: str
    blocks: tuple[DataFrame, ...]
    empty_columns: tuple[object, ...] = ()


class CASTableOperationError(RuntimeError):
    def __init__(self, operation: str) -> None:
        self.operation = operation
        super().__init__(
            f"CAS table {operation} failed"
        )


class CASTablePromoteError(CASTableOperationError):
    def __init__(self, kind: Literal["failed", "name_conflict", "unconfirmed"]) -> None:
        self.kind = kind
        super().__init__("promote")


@contextmanager
def _table_operation(operation: str) -> Iterator[None]:
    try:
        yield
    except SWATError as exc:
        raise CASTableOperationError(operation) from exc


def _check_cas_status(action: str, result: CASResults) -> None:
    if result.severity > 1:
        status = result.status or "no CAS status reported"
        raise SWATError(f"{action} failed: {status}")


class Gateway(Reader, Writer, Promoter):
    def __init__(self, session: CAS) -> None:
        self._session = session

    def exists(self, name: str, *, caslib: str) -> bool:
        return self._scope(name, caslib=caslib, operation="exists") != 0

    def is_global(self, name: str, *, caslib: str) -> bool:
        return self._scope(name, caslib=caslib, operation="is_global") == 2

    def _scope(self, name: str, *, caslib: str, operation: str) -> int:
        with _table_operation(operation):
            result = self._retrieve("table.tableExists", name=name, caslib=caslib)
            status = result["exists"]
            if status not in (0, 1, 2):
                raise ValueError("Unexpected existence status")
            return status

    def list_tables(self, *, caslib: str) -> list[str]:
        with _table_operation("list_tables"):
            result = self._retrieve("table.tableInfo", caslib=caslib)
            if "TableInfo" not in result:
                return []
            return result["TableInfo"]["Name"].tolist()

    def read(
        self,
        name: str,
        *,
        caslib: str,
        columns: Sequence[str] | None = None,
        where: str | None = None,
        limit: int | None = None,
    ) -> DataFrame:
        fetched = self.read_fetch(name, caslib=caslib, columns=columns, where=where, limit=limit)
        if fetched.blocks:
            return concat([DataFrame(frame) for frame in fetched.blocks], ignore_index=True)
        return DataFrame(columns=list(fetched.empty_columns))

    def read_fetch(
        self,
        name: str,
        *,
        caslib: str,
        columns: Sequence[str] | None = None,
        where: str | None = None,
        limit: int | None = None,
    ) -> FetchTable:
        """Read the original SWAT blocks before pandas can change their values or metadata."""
        if limit is not None and (
            not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= _MAX_FETCH_ROW
        ):
            raise ValueError(f"limit must be an integer between 1 and {_MAX_FETCH_ROW}")

        table = {"name": name, "caslib": caslib}
        if where is not None:
            table["where"] = where

        with _table_operation("read"):
            projection = {} if columns is None else {"fetchvars": list(columns)}
            result = self._retrieve(
                "table.fetch", table=table, index=False,
                to=_MAX_FETCH_ROW if limit is None else limit, **projection,
            )

            blocks: list[tuple[int, DataFrame]] = []
            for key, frame in result.items():
                match = _FETCH_KEY.fullmatch(key) if isinstance(key, str) else None
                if match is not None:
                    if not isinstance(frame, DataFrame):
                        raise ValueError("Unexpected fetch block")
                    blocks.append((int(match.group(1) or "0"), frame))

            if blocks:
                blocks.sort(key=lambda block: block[0])
                return FetchTable(caslib, name, tuple(frame for _, frame in blocks))

            # Some CAS responses omit Fetch entirely when the filter matches no rows.
            if self._retrieve("simple.numRows", table=table)["numrows"] != 0:
                raise ValueError("Missing fetch blocks for a nonempty result")
            if columns is not None:
                return FetchTable(caslib, name, (), tuple(columns))
            result = self._retrieve("table.columnInfo", table={"name": name, "caslib": caslib})
            return FetchTable(caslib, name, (), tuple(result["ColumnInfo"]["Column"].tolist()))

    def write(
        self, name: str, data: DataFrame, *, caslib: str, replace: bool = False
    ) -> None:
        if not isinstance(data, DataFrame):
            raise TypeError("data must be a pandas DataFrame")
        with _table_operation("write"):
            result = self._session.upload(
                data, casout={"name": name, "caslib": caslib, "replace": replace, "promote": False}
            )
            _check_cas_status("CAS.upload", result)
            if result.get("casTable") is None:
                raise ValueError("Upload did not return a CAS table")

    def promote(self, name: str, *, caslib: str, target: str) -> None:
        if get_option("cas.connection_retries") != 1:
            raise CASTablePromoteError("failed")

        try:
            response = None
            # retrieve() can resubmit a CAS action after a server retry response.
            self._session.invoke(
                "table.promote", name=name, caslib=caslib, target=target,
                targetLib=caslib, drop=True,
            )
            for response in self._session:
                pass
        except SWATCASActionError as exc:
            response = exc.response
        except Exception as exc:
            raise CASTablePromoteError("unconfirmed") from exc

        try:
            self._confirm_promotion(response, target)
        except (AttributeError, TypeError, ValueError, SWATError) as exc:
            raise CASTablePromoteError("unconfirmed") from exc

    @staticmethod
    def _confirm_promotion(response: CASResponse | None, target: str) -> None:
        if response is None or response.disposition is None:
            raise CASTablePromoteError("unconfirmed")
        disposition = response.disposition
        if disposition.status_code in (RETRY_ACTION_CODE, SESSION_ABORTED_CODE):
            raise CASTablePromoteError("unconfirmed")
        if disposition.severity == 0 and disposition.status_code in (None, 0):
            return
        if disposition.severity != 2:
            raise CASTablePromoteError("unconfirmed")

        # Match the CAS diagnostic for this target, never infer ownership from visibility.
        collision = f"The target table {target} of the promotion already exists.".casefold()
        messages = [disposition.status or ""]
        if disposition.status_code is not None:
            messages.extend(response.messages)
        for message in messages:
            diagnostic = message.strip().casefold().removeprefix("error: ")
            if diagnostic in (collision, collision + " please specify a different name."):
                raise CASTablePromoteError("name_conflict")
        raise CASTablePromoteError("failed")

    def _retrieve(self, action: str, **kwargs: object) -> CASResults:
        result = self._session.retrieve(action, **kwargs)
        _check_cas_status(action, result)
        return result
