"""Keep an already encoded JSON batch in a temporary file while it is in use."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

from .protocols import ArtifactRef, ArtifactStore


@dataclass(frozen=True)
class JsonArtifactBatch:
    """The encoded JSON text and its original row count."""

    text: str
    row_count: int


class JsonArtifactStore(ArtifactStore[JsonArtifactBatch]):
    def __init__(self, directory: Path) -> None:
        self._directory = directory.absolute()

    @contextmanager
    def materialize(self, rows: JsonArtifactBatch) -> Iterator[ArtifactRef]:
        """Yield a closed UTF-8 file and remove it when the scope ends."""
        file = NamedTemporaryFile(mode="wb", suffix=".json", dir=self._directory, delete=False)
        path = Path(file.name)
        failure = None
        try:
            try:
                file.write(rows.text.encode("utf-8"))
            except BaseException as error:
                try:
                    file.close()
                except OSError as close_error:
                    error.add_note(f"Could not close the JSON artifact: {close_error}")
                raise
            else:
                file.close()

            yield ArtifactRef(path=path, row_count=rows.row_count)
        except BaseException as error:
            failure = error
            raise
        finally:
            try:
                path.unlink(missing_ok=True)
            except OSError as cleanup_error:
                if failure is None:
                    raise
                failure.add_note(f"Could not delete the JSON artifact: {cleanup_error}")
