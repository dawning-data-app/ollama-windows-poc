"""Write one temporary JSON Lines file per batch of CAS matches."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile

from viya_cron.windows_llm.searcher import MatchRows

from .protocols import ArtifactRef


class JsonlArtifactStore:
    def __init__(self, directory: Path) -> None:
        self._directory = directory.absolute()

    @contextmanager
    def materialize(self, rows: MatchRows) -> Iterator[ArtifactRef]:
        """Yield a closed, readable file and remove it when the scope ends."""
        if not rows.columns.is_unique or not all(isinstance(column, str) for column in rows.columns):
            raise ValueError("CAS column names must be unique strings.")

        row_count = len(rows.index)
        file = NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", suffix=".jsonl",
            dir=self._directory, delete=False,
        )
        path = Path(file.name)
        failure = None
        try:
            try:
                if row_count and not len(rows.columns):
                    # Pandas omits rows when there are no columns.
                    file.write("{}\n" * row_count)
                elif row_count:
                    rows.to_json(
                        file, orient="records", lines=True, date_format="iso",
                        date_unit="ns", double_precision=15, force_ascii=False,
                    )
            except BaseException as error:
                try:
                    file.close()
                except OSError as close_error:
                    error.add_note(f"Could not close the JSONL artifact: {close_error}")
                raise
            else:
                file.close()

            yield ArtifactRef(path=path, row_count=row_count)
        except BaseException as error:
            failure = error
            raise
        finally:
            try:
                path.unlink(missing_ok=True)
            except OSError as cleanup_error:
                if failure is None:
                    raise
                failure.add_note(f"Could not delete the JSONL artifact: {cleanup_error}")
