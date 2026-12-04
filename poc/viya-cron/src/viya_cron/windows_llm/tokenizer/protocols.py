"""Interface for counting the tokens in a single text segment."""

from typing import Protocol


class Tokenizer(Protocol):
    def count_tokens(self, text: str) -> int:
        """Return the number of tokens in the supplied text."""
        ...
