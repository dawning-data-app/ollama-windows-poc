"""Write and confirm one verified answer in a caller-managed CAS session."""

from dataclasses import asdict, dataclass
import json

from pandas import DataFrame

from viya_cron.integration.table.gateway import Gateway


@dataclass(frozen=True)
class AnswerSourceRef:
    caslib: str
    table_name: str
    row_id: str | int | float

    def __post_init__(self) -> None:
        if isinstance(self.row_id, str):
            if not self.row_id.strip():
                raise ValueError("Source row_id must not be blank")
        elif isinstance(self.row_id, bool) or not isinstance(self.row_id, (int, float)):
            raise ValueError("Source row_id must be text or a number")


@dataclass(frozen=True)
class VerifiedAnswer:
    question_id: str
    answer_text: str
    sources: tuple[AnswerSourceRef, ...]


class WriterWriteError(RuntimeError):
    """CAS did not confirm the upload."""


class WriterReadbackError(RuntimeError):
    """CAS accepted the upload, but the stored contents could not be confirmed."""


class Writer:
    def __init__(self, gateway: Gateway) -> None:
        self._gateway = gateway

    def write(self, result: VerifiedAnswer, *, caslib: str, table_name: str) -> None:
        """Create a session table and confirm its single row."""
        if not result.question_id.strip():
            raise ValueError("question_id must not be blank")
        if not result.sources:
            raise ValueError("A verified answer requires at least one source")

        sources_json = json.dumps(
            [asdict(source) for source in result.sources], ensure_ascii=False, allow_nan=False
        )
        expected = DataFrame(
            {
                "question_id": [result.question_id],
                # SWAT strips trailing whitespace from CAS text during REST readback.
                "answer_text": [result.answer_text.rstrip()],
                "sources_json": [sources_json],
            },
            dtype=object,
        )

        try:
            self._gateway.write(table_name, expected, caslib=caslib, replace=False)
        except Exception as exc:
            raise WriterWriteError("CAS answer upload was not confirmed") from exc

        try:
            actual = self._gateway.read(table_name, caslib=caslib)
        except Exception as exc:
            raise WriterReadbackError("Unable to read the CAS answer table") from exc

        if not actual.astype(object).reset_index(drop=True).equals(expected):
            raise WriterReadbackError("CAS readback did not match the answer row")
