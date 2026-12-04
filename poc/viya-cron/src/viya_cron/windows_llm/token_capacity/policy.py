"""Decide whether a request fits in the model's remaining token budget."""

from enum import Enum


class TokenCapacityDecision(Enum):
    FITS = "fits"
    DOES_NOT_FIT = "does_not_fit"


class TokenCapacityPolicy:
    @staticmethod
    def evaluate(*, remaining_tokens: int, required_tokens: int) -> TokenCapacityDecision:
        """Compare two caller-supplied counts that use the same token accounting."""
        for name, count in (
            ("remaining_tokens", remaining_tokens),
            ("required_tokens", required_tokens),
        ):
            if type(count) is not int:
                raise TypeError(f"{name} must be a built-in int.")
            if count < 0:
                raise ValueError(f"{name} must be nonnegative.")

        if remaining_tokens >= required_tokens:
            return TokenCapacityDecision.FITS
        return TokenCapacityDecision.DOES_NOT_FIT
