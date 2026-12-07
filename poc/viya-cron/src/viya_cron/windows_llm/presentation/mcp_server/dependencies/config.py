"""Validate the read-only CAS MCP service settings."""

from dataclasses import dataclass, field

TOKEN_ENV = "VIYA_CAS_MCP_TOKEN"


@dataclass(frozen=True, slots=True)
class MCPServerConfig:
    caslib: str
    table_name: str
    search_columns: tuple[str, ...]
    token: str = field(repr=False)
    port: int
    approved_table_names: tuple[str, ...] = ()
    approved_tables: frozenset[str] = field(init=False)

    def __post_init__(self) -> None:
        if not 1 <= self.port <= 65535:
            raise ValueError("Port must be between 1 and 65535.")
        if (
            not self.caslib.strip()
            or not self.table_name.strip()
            or any(not column.strip() for column in self.search_columns)
        ):
            raise ValueError("CAS library, table and search column names must contain nonblank characters.")
        if any(not name.strip() for name in self.approved_table_names):
            raise ValueError("Approved CAS table names must contain nonblank characters.")
        if isinstance(self.search_columns, str):
            raise TypeError("columns must be a sequence of column names")

        search_columns = tuple(self.search_columns)
        if not search_columns:
            raise ValueError("at least one search column is required")
        token = self.token
        if not token or not token.isascii() or not token.isprintable() or any(char.isspace() for char in token):
            raise ValueError(f"{TOKEN_ENV} must contain a nonblank ASCII Bearer token without whitespace.")

        approved_table_names = tuple(self.approved_table_names)
        object.__setattr__(self, "search_columns", search_columns)
        object.__setattr__(self, "approved_table_names", approved_table_names)
        object.__setattr__(self, "approved_tables", frozenset((self.table_name, *approved_table_names)))
