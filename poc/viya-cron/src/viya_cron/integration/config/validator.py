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
    _HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", re.IGNORECASE | re.ASCII)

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
        if any(char in "?#\\" or char.isspace() or category(char) == "Cc" for char in value):
            return False
        try:
            url = urlsplit(value)
            hostname = url.hostname
            if url.scheme != "https" or not hostname:
                return False
            if "@" in url.netloc or "," in url.netloc or not cls._AUTHORITY.fullmatch(url.netloc):
                return False
            # urlsplit validates bracketed address literals.
            if not url.netloc.startswith("[") and not cls._is_dns_hostname(hostname):
                return False
            port = url.port
        except ValueError:
            return False
        return port is None or 1 <= port <= 65535

    @classmethod
    def _is_dns_hostname(cls, hostname: str) -> bool:
        try:
            name = hostname.encode("idna").decode("ascii").removesuffix(".")
        except UnicodeError:
            return False
        return len(name) <= 253 and all(cls._HOST_LABEL.fullmatch(label) for label in name.split("."))

    @staticmethod
    def _is_relative_ca_path(value: str) -> bool:
        if "\0" in value:
            return False
        return all(
            not path.anchor and ".." not in path.parts
            for path in (PurePosixPath(value), PureWindowsPath(value))
        )
