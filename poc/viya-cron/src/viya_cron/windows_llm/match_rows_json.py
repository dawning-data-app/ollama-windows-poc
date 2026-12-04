"""Encode a complete batch of CAS matches as a single JSON line."""

import re

from viya_cron.windows_llm.searcher import MatchRows


_UNICODE_LINE_BREAKS = re.compile("[\u0085\u2028\u2029]")


class MatchRowsJsonEncoder:
    @staticmethod
    def encode(rows: MatchRows) -> str:
        """Return a compact JSON array in input row order."""
        if not rows.columns.is_unique or not all(isinstance(column, str) for column in rows.columns):
            raise ValueError("CAS column names must be unique strings.")

        if not len(rows.columns):
            # Pandas omits rows when there are no columns.
            return "[" + ",".join("{}" for _ in rows.index) + "]"

        text = rows.to_json(
            orient="records",
            date_format="iso",
            date_unit="ns",
            double_precision=15,
            force_ascii=False,
        )
        # JSON permits these Unicode line breaks inside strings, so escape them as well.
        return _UNICODE_LINE_BREAKS.sub(lambda match: f"\\u{ord(match[0]):04x}", text)
