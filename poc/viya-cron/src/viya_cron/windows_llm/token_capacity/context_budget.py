"""Calculate the token capacity available for additional input context."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ContextBudget:
    """A budget built from nonnegative token counts supplied by the caller."""

    context_window: int
    system_tokens: int
    question_tokens: int
    reserved_output_tokens: int
    runtime_overhead_tokens: int
    safety_margin: int

    @property
    def available_tokens(self) -> int:
        return max(
            0,
            self.context_window
            - self.system_tokens
            - self.question_tokens
            - self.reserved_output_tokens
            - self.runtime_overhead_tokens
            - self.safety_margin,
        )
