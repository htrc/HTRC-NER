"""Pairtree path resolution and page-level volume streaming."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Iterator
import os
import re
import zipfile

from .exceptions import (
    CorruptZipError,
    NoReadablePagesError,
    NoTextPagesError,
    VolumeReadError,
    ZipNotFoundError,
    ZipPermissionError,
    ZipReadError,
)


PAGE_SEQUENCE_PATTERNS = (
    re.compile(r"(?P<sequence>\d{8})"),
    re.compile(r".+_(?P<sequence>\d{8})"),
    re.compile(r".+_(?P<sequence>\d{6})"),
)
NON_PAGE_TEXT_FILENAMES = frozenset({"notes.txt", "pagedata.txt"})


@dataclass(frozen=True)
class Page:
    """One page read from a HathiTrust volume archive."""

    sequence: str
    text: str
    source_name: str


@dataclass
class VolumeReadStats:
    """Operational counters collected while streaming one volume."""

    total_page_files: int = 0
    yielded_pages: int = 0
    failed_pages: int = 0
    decoding_warnings: int = 0
    failed_page_examples: list[str] = field(default_factory=list)
    decoding_warning_examples: list[str] = field(default_factory=list)

    def record_page_failure(self, page_name: str, error: Exception | str) -> None:
        self.failed_pages += 1
        if len(self.failed_page_examples) < 5:
            self.failed_page_examples.append(f"{page_name}: {error}")

    def record_decoding_warning(self, page_name: str) -> None:
        self.decoding_warnings += 1
        if len(self.decoding_warning_examples) < 5:
            self.decoding_warning_examples.append(page_name)


def split_htid(htid: str) -> tuple[str, str]:
    """Split an HTID into its namespace and local identifier."""
    if "." in htid:
        namespace, local_id = htid.split(".", 1)
    elif ":" in htid:
        namespace, local_id = htid.split(":", 1)
    else:
        raise ValueError(f"HTID has no recognized namespace separator: {htid}")

    if not namespace or not local_id:
        raise ValueError(f"HTID is incomplete: {htid}")
    return namespace, local_id


def pairtree_encode(value: str) -> str:
    """Apply the encoding used by HTRC Pairtree ZIP storage."""
    return value.replace(":", "+").replace("/", "=")


def htid_to_zip_path(htid: str, pairtree_root: Path) -> Path:
    """Compute the Pairtree ZIP path for an HTID without directory traversal."""
    namespace, local_id = split_htid(htid)
    encoded_id = pairtree_encode(local_id)
    chunks = [encoded_id[index : index + 2] for index in range(0, len(encoded_id), 2)]
    return (
        pairtree_root
        / namespace
        / "pairtree_root"
        / Path(*chunks)
        / encoded_id
        / f"{encoded_id}.zip"
    )


def htid_to_output_path(htid: str, output_root: Path) -> Path:
    """Return a Pairtree-mirrored compressed path for one entity TSV."""
    namespace, local_id = split_htid(htid)
    encoded_id = pairtree_encode(local_id)
    encoded_htid = pairtree_encode(htid)
    chunks = [encoded_id[index : index + 2] for index in range(0, len(encoded_id), 2)]
    return (
        output_root
        / namespace
        / "pairtree_root"
        / Path(*chunks)
        / encoded_id
        / f"{encoded_htid}.tsv.gz"
    )


def htid_to_flat_output_path(htid: str, output_root: Path) -> Path:
    """Return a flat output path with a filesystem-safe HTID filename."""
    split_htid(htid)
    return output_root / f"{pairtree_encode(htid)}.tsv.gz"


def get_zip_size_mb(zip_path: Path) -> float:
    """Return a volume archive's compressed size in megabytes."""
    return zip_path.stat().st_size / (1024 * 1024)


def _decode_page(data: bytes) -> tuple[str, bool]:
    try:
        return data.decode("utf-8"), False
    except UnicodeDecodeError:
        return data.decode("latin-1"), True


def stream_volume_pages(
    zip_path: Path,
    stats: VolumeReadStats | None = None,
) -> Iterator[Page]:
    """Yield readable pages while preserving source page sequences."""
    read_stats = stats if stats is not None else VolumeReadStats()
    try:
        with zipfile.ZipFile(zip_path, "r") as archive:
            text_names = sorted(
                name for name in archive.namelist() if name.lower().endswith(".txt")
            )
            if not text_names:
                raise NoTextPagesError(f"No text pages were found in {zip_path}")

            page_entries = []
            seen_sequences = set()
            for name in text_names:
                if Path(name).name.lower() in NON_PAGE_TEXT_FILENAMES:
                    continue

                sequence = _page_sequence_from_name(name)
                if sequence is None:
                    read_stats.record_page_failure(
                        name,
                        "filename does not contain a recognized page sequence",
                    )
                    continue
                if sequence in seen_sequences:
                    read_stats.record_page_failure(
                        name,
                        f"duplicate page sequence '{sequence}'",
                    )
                    continue
                seen_sequences.add(sequence)
                page_entries.append((sequence, name))

            if not page_entries:
                raise NoReadablePagesError(
                    f"No readable page entries were found in {zip_path}"
                )

            read_stats.total_page_files = len(page_entries)

            for sequence, name in sorted(page_entries):
                try:
                    text, used_latin1 = _decode_page(archive.read(name))
                except (zipfile.BadZipFile, PermissionError, OSError):
                    raise
                except Exception as error:
                    read_stats.record_page_failure(
                        name,
                        f"{type(error).__name__}: {error}",
                    )
                    continue
                if used_latin1:
                    read_stats.record_decoding_warning(name)
                read_stats.yielded_pages += 1
                yield Page(sequence=sequence, text=text, source_name=name)
            if read_stats.yielded_pages == 0:
                raise NoReadablePagesError(
                    f"No readable pages were found in {zip_path}"
                )
    except (NoTextPagesError, NoReadablePagesError):
        raise
    except zipfile.BadZipFile as error:
        raise CorruptZipError(zip_path, str(error)) from error
    except FileNotFoundError as error:
        raise ZipNotFoundError(zip_path, str(error)) from error
    except PermissionError as error:
        raise ZipPermissionError(zip_path, str(error)) from error
    except OSError as error:
        raise ZipReadError(zip_path, str(error)) from error


def _page_sequence_from_name(name: str) -> str | None:
    stem = Path(name).stem
    for pattern in PAGE_SEQUENCE_PATTERNS:
        match = pattern.fullmatch(stem)
        if match is not None:
            return match.group("sequence")
    return None


def find_jsonld_path(htid: str, metadata_root: Path) -> Path | None:
    """Locate the compressed Bibframe JSON-LD metadata for an HTID."""
    namespace, _ = split_htid(htid)
    filename = f"{pairtree_encode(htid)}.json.bz2"
    for batch_directory in _metadata_batch_directories(
        str(metadata_root.resolve()),
        namespace,
    ):
        candidate = batch_directory / filename
        if candidate.is_file():
            return candidate

    return None


@lru_cache(maxsize=None)
def _metadata_batch_directories(
    metadata_root: str,
    namespace: str,
) -> tuple[Path, ...]:
    """Cache stable Bibframe batch directories within one worker process."""
    namespace_dir = Path(metadata_root) / namespace
    if not namespace_dir.is_dir():
        return ()

    try:
        with os.scandir(namespace_dir) as batches:
            return tuple(
                sorted(
                    Path(batch.path)
                    for batch in batches
                    if batch.is_dir()
                )
            )
    except PermissionError as error:
        raise VolumeReadError(
            f"Metadata directory cannot be read: {namespace_dir}"
        ) from error
