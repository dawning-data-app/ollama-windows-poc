"""Find rows by matching a keyword in selected DataFrame columns."""

from collections.abc import Sequence

from pandas import DataFrame


type MatchRows = DataFrame


class Searcher:
    def __init__(self, *, columns: Sequence[str]) -> None:
        if isinstance(columns, str):
            raise TypeError("columns must be a sequence of column names")
        self._columns = tuple(columns)
        if not self._columns:
            raise ValueError("at least one search column is required")

    def search(self, df: DataFrame, keyword: str) -> MatchRows:
        """Return complete rows with a literal, case-insensitive text match."""
        if not keyword.strip():
            raise ValueError("keyword must contain a non-whitespace character")

        candidates = df.loc[:, list(self._columns)]
        needle = keyword.casefold()
        matches = [
            any(isinstance(value, str) and needle in value.casefold() for value in row)
            for row in candidates.itertuples(index=False, name=None)
        ]
        return df.iloc[matches]
