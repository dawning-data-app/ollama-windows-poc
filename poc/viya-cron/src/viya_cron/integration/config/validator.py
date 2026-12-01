"""Validate the CAS configuration schema without consulting the environment."""

from collections.abc import Mapping
from dataclasses import fields
from pathlib import PurePosixPath, PureWindowsPath
import re
from unicodedata import category
from urllib.parse import urlsplit

from .models import Config


class Validator:
    _AUTHORITY = re.compile(r"(?:\[[^\[\]]+\]|[^\[\]:]+)(?::[0-9]+)?")

    @classmethod
    def validate(cls, values: Mapping[str, str]) -> bool:
        """Return whether the mapping satisfies the CAS configuration schema."""
        keys = {
            config_field.name: config_field.metadata["env_key"]
            for config_field in fields(Config)
        }
        if set(values) != set(keys.values()):
            return False
        if any(not isinstance(value, str) or not value.strip() for value in values.values()):
            return False
        return (
            cls._is_https_endpoint(values[keys["cas_url"]])
            and values[keys["auth_mode"]] == "password"
            and cls._is_relative_ca_path(values[keys["ca_path"]])
        )

    @classmethod
    def _is_https_endpoint(cls, value: str) -> bool:
        if any(char in ",@?#\\" or char.isspace() or category(char) == "Cc" for char in value):
            return False
        try:
            url = urlsplit(value)
            if url.scheme != "https" or not url.hostname or not cls._AUTHORITY.fullmatch(url.netloc):
                return False
            port = url.port
        except ValueError:
            return False
        return port is None or 1 <= port <= 65535

    @staticmethod
    def _is_relative_ca_path(value: str) -> bool:
        if "\0" in value:
            return False
        return all(
            not path.anchor and ".." not in path.parts
            for path in (PurePosixPath(value), PureWindowsPath(value))
        )
