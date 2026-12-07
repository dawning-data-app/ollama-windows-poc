"""Read CAS tables from one configured library through a local MCP service."""

import argparse
import getpass
import os
from pathlib import Path
import sys
import warnings

from swat import CAS

from viya_cron.integration.config.loader import Loader
from viya_cron.integration.config.models import Config
from viya_cron.integration.connection.factory import Factory

from .app import create_server
from .dependencies.config import TOKEN_ENV


def _read_password() -> str:
    if not sys.stdin.isatty():
        raise ValueError("CAS password input requires an interactive terminal.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            return getpass.getpass("SAS Viya password: ")
    except (getpass.GetPassWarning, EOFError, OSError, KeyboardInterrupt):
        raise ValueError("Unable to read the CAS password without echo.") from None


def main(argv: list[str] | None = None, *, prog: str | None = None) -> None:
    parser = argparse.ArgumentParser(prog=prog, description=__doc__, allow_abbrev=False)
    parser.add_argument("--input-root", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--caslib", required=True)
    args = parser.parse_args(argv)
    if not args.input_root.is_absolute() or not args.config.is_absolute():
        parser.error("--input-root and --config must be absolute paths.")
    try:
        config = Config.create(Loader.load(args.config))
        with (args.input_root / config.ca_path).open("rb") as ca_file:
            if not ca_file.read(1):
                raise ValueError("Empty CA file.")
    except (OSError, ValueError):
        parser.error("CAS configuration or CA file is invalid or unreadable.")
    try:
        provider = Factory(CAS, input_root=args.input_root).create(config, _read_password())
        server = create_server(
            provider,
            caslib=args.caslib,
            token=os.environ.get(TOKEN_ENV, ""),
            port=args.port,
        )
    except ValueError as error:
        parser.error(str(error))

    server.run(transport="streamable-http")
