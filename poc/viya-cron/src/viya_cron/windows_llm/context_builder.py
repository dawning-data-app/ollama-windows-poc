"""Build a context part from text or a scoped file reference."""

from typing import Protocol

from viya_cron.windows_llm.artifact_store import ArtifactRef


class ContextBuilder[PartT](Protocol):
    def build(self, prepared: str | ArtifactRef) -> PartT:
        """Wrap prepared context in one part for the consumer."""
        ...
