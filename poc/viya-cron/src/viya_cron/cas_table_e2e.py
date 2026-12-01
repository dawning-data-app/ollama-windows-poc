"""Run the operator's login and session-table checks against an approved CAS."""

import argparse
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime
import getpass
import json
from os import devnull
from pathlib import Path
import platform
import subprocess
import sys
from uuid import uuid4
import warnings

from pandas import DataFrame
from pandas.testing import assert_frame_equal
import swat
from swat.exceptions import SWATError

from .integration.config.loader import Loader
from .integration.config.models import Config
from .integration.connection.factory import Factory
from .integration.connection.protocols import ConnectionProvider
from .integration.table.gateway import CASTableOperationError, Gateway


_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_CLEANUP_NOTE = "Unable to clean up CAS session"
_TABLE_FAILURE_PREFIXES = {
    "write": ("CAS.upload failed:",),
    "read": ("table.fetch failed:", "simple.numRows failed:", "table.columnInfo failed:"),
}


class _PreflightError(ValueError):
    pass


class _ArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise _PreflightError("invalid_arguments")


class _CheckFailed(RuntimeError):
    def __init__(self, reason: str, *, definitive: bool) -> None:
        super().__init__(reason)
        self.definitive = definitive


def _git(project_root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "--no-optional-locks", "-C", str(project_root), *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout


def _verified_commit(project_root: Path) -> str:
    tracked_paths = ("src", "pyproject.toml", "uv.lock", ".python-version")
    try:
        commit = _git(project_root, "rev-parse", "--verify", "HEAD^{commit}").strip()
        _git(
            project_root, "ls-files", "--error-unmatch", "--",
            "src/viya_cron/cas_table_e2e.py", *tracked_paths[1:],
        )
        if _git(project_root, "status", "--porcelain=v1", "--untracked-files=all", "--",
                *tracked_paths):
            raise _PreflightError("project_inputs_changed")

        # Also check ignored source files. Ordinary Python import caches are expected.
        for name in _git(project_root, "ls-files", "--others", "-z", "--", "src").split("\0"):
            if name and (
                Path(name).parent.name != "__pycache__" or Path(name).suffix != ".pyc"
            ):
                raise _PreflightError("project_inputs_changed")
    except (OSError, subprocess.CalledProcessError, UnicodeError):
        raise _PreflightError("commit_unverified") from None
    return commit


def _load_config(input_root: Path, config_path: Path) -> Config:
    if not input_root.is_absolute() or not config_path.is_absolute():
        raise _PreflightError("absolute_paths_required")
    try:
        if not input_root.is_dir() or not config_path.is_file():
            raise _PreflightError("invalid_config")
        config = Config.create(Loader.load(config_path))
    except (OSError, ValueError):
        raise _PreflightError("invalid_config") from None

    ca_path = input_root / config.ca_path
    try:
        if not ca_path.is_file():
            raise _PreflightError("invalid_ca_file")
        with ca_path.open("rb") as ca_file:
            if not ca_file.read(1):
                raise _PreflightError("invalid_ca_file")
    except OSError:
        raise _PreflightError("invalid_ca_file") from None
    return config


def _read_password() -> str:
    if not sys.stdin.isatty():
        raise _PreflightError("hidden_terminal_required")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            password = getpass.getpass("SAS Viya password: ")
    except (getpass.GetPassWarning, EOFError, OSError, KeyboardInterrupt):
        raise _PreflightError("hidden_input_unavailable") from None
    if not password or password.startswith("authinfo={"):
        raise _PreflightError("invalid_password_input")
    return password


def _check_data(actual: DataFrame, expected: DataFrame) -> None:
    if list(actual.columns) != list(expected.columns) or len(actual) != len(expected):
        raise _CheckFailed("data_mismatch", definitive=True)
    try:
        assert_frame_equal(
            actual.sort_values("id", ignore_index=True), expected,
            check_dtype=False, check_exact=True,
        )
    except (AssertionError, TypeError, ValueError):
        raise _CheckFailed("data_mismatch", definitive=True) from None


def _run_checks(
    provider: ConnectionProvider[swat.CAS], caslib: str, evidence: dict[str, object],
) -> int:
    stage = "connection"
    body_error = None
    try:
        with provider.connect() as session:
            evidence["connection"] = "passed"
            try:
                stage = "login"
                severity = session.builtins.serverStatus().severity
                if severity > 1:
                    raise _CheckFailed("login_rejected", definitive=True)
                if severity != 0:
                    raise _CheckFailed("login_unconfirmed", definitive=False)
                evidence["login"] = "passed"

                stage = "write"
                name = f"e2e_{uuid4().hex[:24]}"
                evidence["table"] = name
                expected = DataFrame({"id": [1, 2], "label": ["alpha", "beta"]})
                gateway = Gateway(session)
                gateway.write(name, expected, caslib=caslib, replace=False)
                evidence["write"] = "passed"

                stage = "read"
                actual = gateway.read(name, caslib=caslib)
                evidence["read"] = "passed"

                stage = "compare"
                _check_data(actual, expected)
                evidence["compare"] = "passed"
            except (Exception, KeyboardInterrupt) as error:
                body_error = error
                raise
            stage = "cleanup"
    except (Exception, KeyboardInterrupt) as error:
        # The provider re-raises the body error, adding a note if cleanup failed.
        cleanup_confirmed = (
            error is body_error and _CLEANUP_NOTE not in getattr(error, "__notes__", ())
        )
        evidence["cleanup"] = "passed" if cleanup_confirmed else "unconfirmed"

        failure = body_error if body_error is not None else error
        reason = f"{stage}_unconfirmed"
        definitive = False
        if isinstance(failure, _CheckFailed):
            reason = str(failure)
            definitive = failure.definitive
        elif isinstance(failure, CASTableOperationError):
            cause = failure.__cause__
            prefixes = _TABLE_FAILURE_PREFIXES.get(stage, ())
            if isinstance(cause, SWATError) and str(cause).startswith(prefixes):
                reason = f"{stage}_rejected"
                definitive = True

        evidence[stage] = "failed" if definitive else "unconfirmed"
        evidence["reason"] = reason
        return 1 if definitive else 3

    evidence["cleanup"] = "passed"
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--input-root", required=True, type=Path)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--caslib", required=True)
    evidence = dict.fromkeys(("connection", "login", "write", "read", "compare", "cleanup"), "not_run")
    evidence.update(
        utc=datetime.now(UTC).isoformat(),
        commit=None,
        python=platform.python_version(),
        swat=swat.__version__,
        table=None,
        reason=None,
    )
    try:
        args = parser.parse_args(argv)
        if not args.caslib.strip():
            raise _PreflightError("invalid_caslib")
        if (
            platform.python_implementation() != "CPython"
            or evidence["python"] != "3.12.12"
            or evidence["swat"] != "1.17.2"
        ):
            raise _PreflightError("unexpected_runtime_version")
        evidence["commit"] = _verified_commit(_PROJECT_ROOT)
        config = _load_config(args.input_root, args.config)
        password = _read_password()
        provider = Factory(swat.CAS, input_root=args.input_root).create(config, password)
    except _PreflightError as error:
        evidence["reason"] = str(error)
        exit_code = 2
    else:
        # SWAT REST can write malformed responses directly to stderr.
        with (
            open(devnull, "w") as discarded,
            redirect_stdout(discarded),
            redirect_stderr(discarded),
            swat.option_context(
                "log.level", "critical",
                "cas.print_messages", False,
                "cas.trace_actions", False,
                "cas.exception_on_severity", None,
                "cas.connection_retries", 1,
            ),
        ):
            exit_code = _run_checks(provider, args.caslib, evidence)

    evidence["status"] = ("passed", "failed", "not_run", "indeterminate")[exit_code]
    print(json.dumps(evidence))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
