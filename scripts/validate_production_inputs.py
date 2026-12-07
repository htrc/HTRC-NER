#!/usr/bin/env python3
"""Validate every production shard before any NER worker is submitted."""

from __future__ import annotations

from pathlib import Path
import argparse
import csv
import os
import sqlite3
import tempfile
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from htrc_ner.language import canonicalize_language
from htrc_ner.model_registry import ner_model_for_marc


SHARD_HEADER = ("htid", "language", "zip_size_bytes")


def normalize_path(value: str | Path) -> Path:
    return Path(os.path.abspath(os.path.expanduser(str(value))))


def load_shard_counts(path: Path) -> dict[Path, tuple[str, int]]:
    records: dict[Path, tuple[str, int]] = {}
    with path.open("r", encoding="utf-8", newline="") as input_file:
        reader = csv.DictReader(input_file, delimiter="\t")
        required = {"path", "language", "record_count"}
        if not required.issubset(reader.fieldnames or ()):
            raise RuntimeError(f"Invalid shard-count header in {path}")
        for row in reader:
            shard_path = normalize_path(row["path"])
            language = canonicalize_language(row["language"])
            record_count = int(row["record_count"])
            if shard_path in records or record_count <= 0:
                raise RuntimeError(f"Invalid shard count for {shard_path}")
            records[shard_path] = (language, record_count)
    return records


def insert_unique_htids(
    connection: sqlite3.Connection,
    htids: list[str],
    shard_path: Path,
) -> None:
    if len(set(htids)) != len(htids):
        raise RuntimeError(f"Duplicate HTID inside shard {shard_path}")
    placeholders = ",".join("?" for _ in htids)
    existing = connection.execute(
        f"SELECT htid FROM seen_htids WHERE htid IN ({placeholders}) LIMIT 1",
        htids,
    ).fetchone()
    if existing is not None:
        raise RuntimeError(
            f"HTID {existing[0]!r} appears in more than one production shard"
        )
    connection.executemany(
        "INSERT INTO seen_htids (htid) VALUES (?)",
        ((htid,) for htid in htids),
    )


def validate_shard(
    shard_path: Path,
    expected_language: str,
    expected_records: int,
    connection: sqlite3.Connection,
) -> int:
    if not shard_path.is_file():
        raise RuntimeError(f"Production shard does not exist: {shard_path}")
    observed_records = 0
    observed_language: str | None = None
    batch: list[str] = []
    with shard_path.open("r", encoding="utf-8", newline="") as input_file:
        reader = csv.DictReader(input_file, delimiter="\t")
        if tuple(reader.fieldnames or ()) != SHARD_HEADER:
            raise RuntimeError(f"Invalid shard header in {shard_path}")
        for row_number, row in enumerate(reader, start=2):
            htid = (row.get("htid") or "").strip()
            language = canonicalize_language(row.get("language") or "")
            zip_size = (row.get("zip_size_bytes") or "").strip()
            if not htid:
                raise RuntimeError(f"Missing HTID in {shard_path}:{row_number}")
            if ner_model_for_marc(language) is None:
                raise RuntimeError(
                    f"Unsupported language {language!r} in {shard_path}:{row_number}"
                )
            if observed_language is None:
                observed_language = language
            elif language != observed_language:
                raise RuntimeError(f"Mixed languages in production shard {shard_path}")
            if language != expected_language:
                raise RuntimeError(
                    f"Shard language {language!r} does not match "
                    f"shard-count language {expected_language!r}: {shard_path}"
                )
            if zip_size:
                try:
                    if int(zip_size) < 0:
                        raise ValueError
                except ValueError as error:
                    raise RuntimeError(
                        f"Invalid ZIP size in {shard_path}:{row_number}"
                    ) from error
            batch.append(htid)
            observed_records += 1
            if len(batch) == 500:
                insert_unique_htids(connection, batch, shard_path)
                batch.clear()
        if batch:
            insert_unique_htids(connection, batch, shard_path)
    if observed_records != expected_records:
        raise RuntimeError(
            f"Shard count mismatch for {shard_path}: expected {expected_records}, "
            f"found {observed_records}"
        )
    return observed_records


def validate_production_inputs(
    shard_manifest: Path,
    shard_counts_path: Path,
    expected_shards: int,
    expected_records: int,
    temporary_root: Path | None = None,
) -> None:
    shard_paths = [
        normalize_path(line.strip())
        for line in shard_manifest.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if len(shard_paths) != expected_shards:
        raise RuntimeError(
            f"Expected {expected_shards:,} shards; found {len(shard_paths):,}"
        )
    if len(set(shard_paths)) != len(shard_paths):
        raise RuntimeError("Shard manifest contains duplicate paths")
    counts = load_shard_counts(shard_counts_path)
    if set(shard_paths) != set(counts):
        raise RuntimeError("Shard manifest and shard-count paths do not match")

    root = temporary_root or Path(os.environ.get("TMPDIR", "/tmp"))
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="htrc_ner_preflight_", dir=root) as directory:
        database_path = Path(directory) / "unique_htids.sqlite3"
        connection = sqlite3.connect(database_path)
        try:
            connection.execute("PRAGMA journal_mode=OFF")
            connection.execute("PRAGMA synchronous=OFF")
            connection.execute("PRAGMA temp_store=MEMORY")
            connection.execute(
                "CREATE TABLE seen_htids (htid TEXT PRIMARY KEY) WITHOUT ROWID"
            )
            total_records = 0
            for index, shard_path in enumerate(shard_paths, start=1):
                language, record_count = counts[shard_path]
                total_records += validate_shard(
                    shard_path,
                    language,
                    record_count,
                    connection,
                )
                if index % 100 == 0:
                    connection.commit()
                if index % 1000 == 0:
                    print(
                        f"Validated {index:,}/{expected_shards:,} shards and "
                        f"{total_records:,} records",
                        flush=True,
                    )
            connection.commit()
        finally:
            connection.close()
    if total_records != expected_records:
        raise RuntimeError(
            f"Expected {expected_records:,} records; validated {total_records:,}"
        )
    print(
        f"Validated {expected_shards:,} shards, {total_records:,} unique HTIDs, "
        "and nine supported language routes."
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--shard-manifest", required=True, type=Path)
    parser.add_argument("--shard-counts", required=True, type=Path)
    parser.add_argument("--expected-shards", required=True, type=int)
    parser.add_argument("--expected-records", required=True, type=int)
    parser.add_argument("--temporary-root", type=Path)
    args = parser.parse_args()
    validate_production_inputs(
        args.shard_manifest,
        args.shard_counts,
        args.expected_shards,
        args.expected_records,
        args.temporary_root,
    )


if __name__ == "__main__":
    main()
