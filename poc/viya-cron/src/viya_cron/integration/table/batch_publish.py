"""Publish a batch and confirm its contents from a separate CAS session."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import uuid4

from pandas import DataFrame
from pandas.testing import assert_frame_equal
from swat import CAS

from ..connection.protocols import ConnectionProvider
from .gateway import CASTableOperationError, Gateway


PUBLISH_COLUMNS = ("question_id", "conclusion", "answer_state", "written_at")
_CLEANUP_NOTE = "Unable to clean up CAS session"


class BatchPublishError(RuntimeError):
    """The batch cannot be published or independently confirmed."""


@dataclass
class PublishProgress:
    """Stages and session cleanup evidence for the operator's CLI."""

    stage: str = "validate"
    cleanup: dict[str, str] = field(default_factory=lambda: dict.fromkeys(
        ("write_session_cleanup", "verify_session_cleanup"), "not_run",
    ))


def _utc_timestamp(value: str) -> str:
    timestamp = datetime.fromisoformat(value)
    if timestamp.tzinfo is None:
        raise ValueError("Expected a timestamp with a timezone")
    return timestamp.astimezone(UTC).isoformat()


def _prepare_batch(data: DataFrame) -> DataFrame:
    if (
        list(data.columns) != list(PUBLISH_COLUMNS)
        or data.empty
        or not all(
            isinstance(value, str) and value == value.rstrip()
            for row in data.itertuples(index=False, name=None) for value in row
        )
        or data["question_id"].eq("").any()
        or not data["question_id"].is_unique
    ):
        raise BatchPublishError("invalid_publish_batch")
    try:
        normalized = data.assign(written_at=data["written_at"].map(_utc_timestamp))
    except (ValueError, OverflowError) as error:
        raise BatchPublishError("validate_failed") from error
    return normalized.astype(object).sort_values("question_id", ignore_index=True)


def _check_publish_data(actual: DataFrame, expected: DataFrame) -> None:
    if list(actual.columns) != list(PUBLISH_COLUMNS) or len(actual) != len(expected):
        raise BatchPublishError("data_mismatch")
    try:
        normalized = actual.assign(written_at=actual["written_at"].map(_utc_timestamp))
        assert_frame_equal(
            normalized.sort_values("question_id", ignore_index=True), expected,
            check_dtype=False, check_exact=True,
        )
    except (AssertionError, TypeError, ValueError, OverflowError) as error:
        raise BatchPublishError("data_mismatch") from error


@contextmanager
def _publish_session(
    provider: ConnectionProvider[CAS], progress: PublishProgress, cleanup_key: str,
) -> Iterator[Gateway]:
    body_error = None
    try:
        with provider.connect() as session:
            progress.cleanup[cleanup_key] = "unconfirmed"
            try:
                yield Gateway(session)
            except (Exception, KeyboardInterrupt) as error:
                body_error = error
                raise
    except (Exception, KeyboardInterrupt) as error:
        if error is body_error and _CLEANUP_NOTE not in getattr(error, "__notes__", ()):
            progress.cleanup[cleanup_key] = "passed"
        raise
    else:
        progress.cleanup[cleanup_key] = "passed"


def _cas_call[T, **P](
    stage: str, operation: Callable[P, T], /, *args: P.args, **kwargs: P.kwargs,
) -> T:
    try:
        return operation(*args, **kwargs)
    except (OSError, AttributeError, KeyError, TypeError, ValueError) as error:
        # CAS transport errors and malformed SWAT responses can escape the Gateway.
        raise CASTableOperationError(stage) from error


def publish_batch(
    provider: ConnectionProvider[CAS],
    data: DataFrame,
    *,
    caslib: str,
    table_name: str,
    progress: PublishProgress | None = None,
) -> None:
    """Return only once the new global table and both session cleanups are confirmed."""
    if progress is None:
        progress = PublishProgress()
    expected = _prepare_batch(data)

    # Keep the names distinct even if the caller chose our normal staging prefix.
    prefix = "e2e_tmp_" if table_name.casefold().startswith("e2e_stg_") else "e2e_stg_"
    staging = prefix + uuid4().hex[:24]
    progress.stage = "open_write_session"
    with _publish_session(provider, progress, "write_session_cleanup") as gateway:
        progress.stage = "check_target"
        if _cas_call(progress.stage, gateway.exists, table_name, caslib=caslib):
            raise BatchPublishError("target_exists")
        progress.stage = "upload"
        _cas_call(progress.stage, gateway.write, staging, expected, caslib=caslib, replace=False)
        progress.stage = "verify_stage"
        actual = _cas_call(progress.stage, gateway.read, staging, caslib=caslib)
        _check_publish_data(actual, expected)
        progress.stage = "promote"
        _cas_call(progress.stage, gateway.promote, staging, caslib=caslib, target=table_name)
        progress.stage = "close_write_session"

    progress.stage = "open_verify_session"
    with _publish_session(provider, progress, "verify_session_cleanup") as gateway:
        progress.stage = "verify_global"
        if not _cas_call(progress.stage, gateway.is_global, table_name, caslib=caslib):
            raise BatchPublishError("global_scope_unconfirmed")
        actual = _cas_call(progress.stage, gateway.read, table_name, caslib=caslib)
        _check_publish_data(actual, expected)
        progress.stage = "close_verify_session"
