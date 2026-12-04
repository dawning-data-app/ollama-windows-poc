"""Build OpenCode message parts from prepared context."""

from typing import Literal, TypedDict

from viya_cron.windows_llm.artifact_store import ArtifactRef
from viya_cron.windows_llm.context_builder import ContextBuilder


class OpenCodeTextPart(TypedDict):
    type: Literal["text"]
    text: str


class OpenCodeFilePart(TypedDict):
    type: Literal["file"]
    mime: Literal["text/plain"]
    filename: str
    url: str


type OpenCodeContextPart = OpenCodeTextPart | OpenCodeFilePart


class OpenCodeContextBuilder(ContextBuilder[OpenCodeContextPart]):
    def build(self, prepared: str | ArtifactRef) -> OpenCodeContextPart:
        if isinstance(prepared, str):
            return {"type": "text", "text": prepared}

        return {
            "type": "file",
            "mime": "text/plain",
            "filename": prepared.path.name,
            "url": prepared.path.as_uri(),
        }
