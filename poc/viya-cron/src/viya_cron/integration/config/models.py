"""The CAS configuration schema and its validated constructor."""

from collections.abc import Mapping
from dataclasses import dataclass, field, fields


@dataclass(frozen=True)
class Config:
    cas_url: str = field(metadata={"env_key": "VIYA_CAS_URL"})
    auth_mode: str = field(metadata={"env_key": "VIYA_CAS_AUTH"})
    username: str = field(metadata={"env_key": "VIYA_CAS_USER"})
    ca_path: str = field(metadata={"env_key": "CAS_CLIENT_SSL_CA_LIST"})

    @classmethod
    def create(cls, values: Mapping[str, str]) -> "Config":
        """Construct a config from a validated snapshot of the input."""
        from .validator import Validator

        snapshot = dict(values)
        if not Validator.validate(snapshot):
            raise ValueError("Invalid CAS configuration")
        return cls(**{
            config_field.name: snapshot[config_field.metadata["env_key"]]
            for config_field in fields(Config)
        })
