"""Atomic TSV and JSON output helpers."""

from collections.abc import Iterable
from pathlib import Path
from typing import Any, TextIO
import csv
import errno
import gzip
import io
import json
import os
import shutil
import uuid

from .config import ENTITY_OUTPUT_HEADERS
from .exceptions import OutputValidationError
from .records import EntityRecord


def is_complete_entity_tsv(
    path: Path,
    *,
    full_validation: bool = True,
) -> bool:
    """Validate an entity TSV, reading checkpoints through EOF when requested."""
    if not path.is_file() or path.stat().st_size == 0:
        return False

    try:
        is_gzip = path.name.endswith(".gz")
        if is_gzip:
            with path.open("rb") as raw_file:
                if raw_file.read(2) != b"\x1f\x8b":
                    return False
        opener = gzip.open if is_gzip else open
        with opener(path, "rt", encoding="utf-8", newline="") as input_file:
            reader = csv.reader(input_file, delimiter="\t")
            if tuple(next(reader, ())) != ENTITY_OUTPUT_HEADERS:
                return False
            if full_validation:
                for row in reader:
                    if len(row) != len(ENTITY_OUTPUT_HEADERS):
                        return False
        if not is_gzip:
            with path.open("rb") as input_file:
                input_file.seek(-1, os.SEEK_END)
                if input_file.read(1) != b"\n":
                    return False
        return True
    except (EOFError, OSError, UnicodeError, csv.Error):
        return False


def write_entity_tsv(
    path: Path,
    records: Iterable[EntityRecord],
    gzip_level: int = 1,
) -> None:
    """Write a complete entity file and publish it with one atomic rename."""
    with AtomicEntityTsvWriter(path, gzip_level=gzip_level) as writer:
        writer.write_records(records)


class AtomicEntityTsvWriter:
    """Stream entity rows to a temporary file and publish only complete output."""

    def __init__(self, path: Path, gzip_level: int = 1):
        if not 0 <= gzip_level <= 9:
            raise ValueError("gzip_level must be between 0 and 9")
        self.path = path
        self.temporary_path = _temporary_path(path)
        self.gzip_level = gzip_level
        self.rows_written = 0
        self._output_file: TextIO | None = None
        self._gzip_file = None
        self._raw_file = None
        self._writer = None

    def __enter__(self) -> "AtomicEntityTsvWriter":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.name.endswith(".gz"):
            self._raw_file = self.temporary_path.open("wb")
            self._gzip_file = gzip.GzipFile(
                filename="",
                mode="wb",
                fileobj=self._raw_file,
                compresslevel=self.gzip_level,
                mtime=0,
            )
            self._output_file = io.TextIOWrapper(
                self._gzip_file,
                encoding="utf-8",
                newline="",
            )
        else:
            self._output_file = self.temporary_path.open(
                "w",
                encoding="utf-8",
                newline="",
            )
        self._writer = csv.writer(
            self._output_file,
            delimiter="\t",
            lineterminator="\n",
        )
        self._writer.writerow(ENTITY_OUTPUT_HEADERS)
        return self

    def write_records(self, records: Iterable[EntityRecord]) -> None:
        if self._writer is None:
            raise RuntimeError("Entity writer is not open.")
        for record in records:
            self._writer.writerow(
                (
                    record.page_seq,
                    record.entity,
                    record.entity_type,
                )
            )
            self.rows_written += 1

    def __exit__(self, exc_type, exc_value, traceback) -> bool:
        try:
            if self._output_file is not None:
                if exc_type is None:
                    self._output_file.flush()
                    if self._raw_file is None:
                        os.fsync(self._output_file.fileno())
                self._output_file.close()
            if self._raw_file is not None and not self._raw_file.closed:
                if exc_type is None:
                    self._raw_file.flush()
                    os.fsync(self._raw_file.fileno())
                self._raw_file.close()

            if exc_type is None:
                if not is_complete_entity_tsv(
                    self.temporary_path,
                    full_validation=False,
                ):
                    raise OutputValidationError(
                        "Temporary entity output failed validation: "
                        f"{self.temporary_path}"
                    )
                os.replace(self.temporary_path, self.path)
        finally:
            if self._output_file is not None and not self._output_file.closed:
                self._output_file.close()
            if self._gzip_file is not None and not self._gzip_file.closed:
                self._gzip_file.close()
            if self._raw_file is not None and not self._raw_file.closed:
                self._raw_file.close()
            self.temporary_path.unlink(missing_ok=True)
        return False


def mirror_entity_tsv(source_path: Path, destination_path: Path) -> None:
    """Publish an atomic flat mirror of a validated canonical entity TSV."""
    if not is_complete_entity_tsv(source_path):
        raise OutputValidationError(
            f"Canonical entity output is incomplete: {source_path}"
        )

    destination_path.parent.mkdir(parents=True, exist_ok=True)
    if destination_path.exists() and os.path.samefile(source_path, destination_path):
        return

    temporary_path = _temporary_path(destination_path)
    try:
        try:
            os.link(source_path, temporary_path)
        except OSError as error:
            if error.errno not in {
                errno.EXDEV,
                errno.EACCES,
                errno.EPERM,
                getattr(errno, "ENOTSUP", errno.EPERM),
            }:
                raise
            with source_path.open("rb") as source_file, temporary_path.open(
                "wb"
            ) as output_file:
                shutil.copyfileobj(source_file, output_file)
                output_file.flush()
                os.fsync(output_file.fileno())

        if not is_complete_entity_tsv(
            temporary_path,
            full_validation=False,
        ):
            raise OutputValidationError(
                f"Temporary flat output failed validation: {temporary_path}"
            )
        os.replace(temporary_path, destination_path)
    finally:
        temporary_path.unlink(missing_ok=True)


def write_json_once(
    path: Path,
    payload: dict[str, Any],
    ignored_fields: frozenset[str] = frozenset(),
) -> None:
    """Create one immutable JSON manifest safely across concurrent tasks."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        _validate_existing_json(path, payload, ignored_fields)
        return

    temporary_path = _temporary_path(path)
    try:
        with temporary_path.open("w", encoding="utf-8") as output_file:
            json.dump(payload, output_file, indent=2, sort_keys=True)
            output_file.write("\n")
            output_file.flush()
            os.fsync(output_file.fileno())
        try:
            os.link(temporary_path, path)
        except FileExistsError:
            _validate_existing_json(path, payload, ignored_fields)
    finally:
        temporary_path.unlink(missing_ok=True)


def atomic_write_json(path: Path, payload: dict[str, Any]) -> Path:
    """Replace one JSON artifact only after its complete contents reach disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = _temporary_path(path)
    try:
        with temporary_path.open("w", encoding="utf-8") as output_file:
            json.dump(payload, output_file, indent=2, sort_keys=True)
            output_file.write("\n")
            output_file.flush()
            os.fsync(output_file.fileno())
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)
    return path


def _validate_existing_json(
    path: Path,
    expected: dict[str, Any],
    ignored_fields: frozenset[str],
) -> None:
    try:
        with path.open("r", encoding="utf-8") as input_file:
            existing = json.load(input_file)
    except (OSError, json.JSONDecodeError) as error:
        raise OutputValidationError(f"Invalid JSON manifest: {path}") from error
    existing_stable = {
        key: value for key, value in existing.items() if key not in ignored_fields
    }
    expected_stable = {
        key: value for key, value in expected.items() if key not in ignored_fields
    }
    if existing_stable != expected_stable:
        raise OutputValidationError(
            f"Existing manifest does not match the current configuration: {path}"
        )


def _temporary_path(path: Path) -> Path:
    suffix = ".tmp.gz" if path.name.endswith(".gz") else ".tmp"
    return path.with_name(
        f"{path.name}.{os.getpid()}_{uuid.uuid4().hex[:8]}{suffix}"
    )
