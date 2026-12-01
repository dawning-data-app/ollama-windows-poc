"""Read a CAS configuration from an explicitly selected dotenv file."""

from collections.abc import Mapping
from pathlib import Path

from dotenv.parser import parse_stream


class Loader:
    @staticmethod
    def load(path: str | Path) -> Mapping[str, str]:
        """Parse UTF-8 assignments while preserving duplicate and syntax errors."""
        values: dict[str, str] = {}
        try:
            with Path(path).open(encoding="utf-8") as stream:
                for binding in parse_stream(stream):
                    if binding.error:
                        raise ValueError(f"Invalid dotenv syntax at line {binding.original.line}")
                    if binding.key is None:
                        continue
                    if binding.value is None:
                        raise ValueError(f"Expected a dotenv assignment at line {binding.original.line}")
                    if binding.key in values:
                        raise ValueError(f"Duplicate dotenv assignment at line {binding.original.line}")
                    values[binding.key] = binding.value
        except UnicodeDecodeError:
            raise ValueError("Configuration file must be UTF-8") from None
        return values
