"""The structured response expected from the OpenCode answer agent."""

from typing import Literal, Self

from pydantic import BaseModel, model_validator


class AgentResponseSchema(BaseModel):
    state: Literal["answered", "no_answer"]
    answer: str | None

    @model_validator(mode="after")
    def validate_answer_state(self) -> Self:
        if self.state == "answered":
            if self.answer is None or not self.answer.strip():
                raise ValueError("An answered response requires a non-blank answer.")
        elif self.answer is not None:
            raise ValueError("A no_answer response requires a null answer.")
        return self
