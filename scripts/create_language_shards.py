#!/usr/bin/env python3
"""Create language-homogeneous NER task shards from the metadata CSV."""

from __future__ import annotations

from collections import Counter
from contextlib import ExitStack
from pathlib import Path
import argparse
import csv
import json
import math
import os
import shutil
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from htrc_ner.language import canonicalize_language
from htrc_ner.model_registry import ner_model_for_marc


SHARD_HEADER = ("htid", "language", "zip_size_bytes")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--metadata-csv", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--target-volumes", type=int, default=100)
    parser.add_argument("--expected-records", type=int)
    parser.add_argument("--overwrite", action="store_true")
    return parser.parse_args()


def _source_signature(path: Path) -> dict[str, object]:
    stat = path.stat()
    return {
        "path": str(path.resolve()),
        "size_bytes": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
    }


def _write_json(path: Path, payload: dict[str, object]) -> None:
    with path.open("w", encoding="utf-8") as output_file:
        json.dump(payload, output_file, indent=2, sort_keys=True)
        output_file.write("\n")
        output_file.flush()
        os.fsync(output_file.fileno())


def stage_records(
    metadata_csv: Path,
    spool_dir: Path,
) -> tuple[Counter[str], int]:
    """Stream the source once and separate records into nine language spools."""
    counts: Counter[str] = Counter()
    total = 0
    spool_dir.mkdir(parents=True)
    with ExitStack() as stack:
        spool_files: dict[str, object] = {}
        with metadata_csv.open("r", encoding="utf-8", newline="") as input_file:
            reader = csv.DictReader(input_file)
            required = {"htid", "lang"}
            if not required.issubset(reader.fieldnames or ()):
                raise RuntimeError(
                    f"Metadata CSV must contain {sorted(required)}: {metadata_csv}"
                )
            for row_number, row in enumerate(reader, start=2):
                htid = (row.get("htid") or "").strip()
                language = canonicalize_language((row.get("lang") or "").strip())
                if not htid:
                    raise RuntimeError(f"Missing HTID at CSV row {row_number}")
                if not language:
                    raise RuntimeError(
                        f"Missing language for {htid} at CSV row {row_number}"
                    )
                if ner_model_for_marc(language) is None:
                    raise RuntimeError(
                        f"Unsupported language {language!r} for {htid} "
                        f"at CSV row {row_number}"
                    )
                if language not in spool_files:
                    spool_files[language] = stack.enter_context(
                        (spool_dir / f"{language}.tsv").open(
                            "w",
                            encoding="utf-8",
                            newline="",
                        )
                    )
                spool_files[language].write(f"{htid}\t{language}\n")
                counts[language] += 1
                total += 1
                if total % 500_000 == 0:
                    print(f"Staged {total:,} records", flush=True)
        for spool_file in spool_files.values():
            spool_file.flush()
            os.fsync(spool_file.fileno())
    return counts, total


def write_shards(
    spool_dir: Path,
    staging_dir: Path,
    final_output_dir: Path,
    counts: Counter[str],
    target_volumes: int,
) -> list[dict[str, object]]:
    """Split each language spool into deterministic fixed-count shards."""
    shard_records: list[dict[str, object]] = []
    for language in sorted(counts):
        expected_shards = math.ceil(counts[language] / target_volumes)
        shard_index = -1
        output_file = None
        writer = None
        record_count = 0
        try:
            with (spool_dir / f"{language}.tsv").open(
                "r",
                encoding="utf-8",
                newline="",
            ) as input_file:
                for source_index, line in enumerate(input_file):
                    if source_index % target_volumes == 0:
                        if output_file is not None:
                            output_file.flush()
                            os.fsync(output_file.fileno())
                            output_file.close()
                            shard_records[-1]["record_count"] = record_count
                        shard_index += 1
                        record_count = 0
                        shard_name = f"{language}_{shard_index:06d}.tsv"
                        staging_path = staging_dir / shard_name
                        final_path = final_output_dir / shard_name
                        output_file = staging_path.open(
                            "w",
                            encoding="utf-8",
                            newline="",
                        )
                        writer = csv.writer(
                            output_file,
                            delimiter="\t",
                            lineterminator="\n",
                        )
                        writer.writerow(SHARD_HEADER)
                        shard_records.append(
                            {
                                "path": str(final_path.resolve()),
                                "language": language,
                                "record_count": 0,
                            }
                        )
                    htid, source_language = line.rstrip("\n").split("\t", 1)
                    writer.writerow((htid, source_language, ""))
                    record_count += 1
            if output_file is not None:
                output_file.flush()
                os.fsync(output_file.fileno())
                output_file.close()
                shard_records[-1]["record_count"] = record_count
                output_file = None
        finally:
            if output_file is not None and not output_file.closed:
                output_file.close()
        actual_shards = shard_index + 1
        if actual_shards != expected_shards:
            raise RuntimeError(
                f"Expected {expected_shards} {language} shards, wrote {actual_shards}"
            )
        print(
            f"{language}: {counts[language]:,} records, {actual_shards:,} shards",
            flush=True,
        )
    return shard_records


def write_manifests(
    staging_dir: Path,
    source: Path,
    counts: Counter[str],
    shard_records: list[dict[str, object]],
    target_volumes: int,
) -> None:
    with (staging_dir / "shards_manifest.txt").open(
        "w",
        encoding="utf-8",
    ) as manifest:
        for record in shard_records:
            manifest.write(f"{record['path']}\n")
        manifest.flush()
        os.fsync(manifest.fileno())

    with (staging_dir / "shard_counts.tsv").open(
        "w",
        encoding="utf-8",
        newline="",
    ) as counts_file:
        writer = csv.DictWriter(
            counts_file,
            fieldnames=("path", "language", "record_count"),
            delimiter="\t",
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(shard_records)
        counts_file.flush()
        os.fsync(counts_file.fileno())

    _write_json(
        staging_dir / "sharding_metadata.json",
        {
            "schema_version": "1.0",
            "created_at_epoch": time.time(),
            "source": _source_signature(source),
            "target_volumes_per_shard": target_volumes,
            "total_records": sum(counts.values()),
            "total_shards": len(shard_records),
            "language_counts": dict(sorted(counts.items())),
        },
    )


def main() -> None:
    args = parse_args()
    if not args.metadata_csv.is_file():
        raise SystemExit(f"Metadata CSV does not exist: {args.metadata_csv}")
    if args.target_volumes <= 0:
        raise SystemExit("--target-volumes must be positive")
    if args.output_dir.exists():
        if not args.overwrite:
            raise SystemExit(
                f"Output directory already exists: {args.output_dir}. "
                "Use --overwrite only when intentionally rebuilding shards."
            )
        shutil.rmtree(args.output_dir)

    staging_dir = args.output_dir.with_name(
        f".{args.output_dir.name}.staging_{os.getpid()}"
    )
    if staging_dir.exists():
        shutil.rmtree(staging_dir)
    staging_dir.mkdir(parents=True)
    spool_dir = staging_dir / ".spool"
    try:
        counts, total = stage_records(args.metadata_csv, spool_dir)
        if args.expected_records is not None and total != args.expected_records:
            raise RuntimeError(
                f"Expected {args.expected_records:,} records, found {total:,}"
            )
        shard_records = write_shards(
            spool_dir,
            staging_dir,
            args.output_dir,
            counts,
            args.target_volumes,
        )
        shutil.rmtree(spool_dir)
        write_manifests(
            staging_dir,
            args.metadata_csv,
            counts,
            shard_records,
            args.target_volumes,
        )
        os.replace(staging_dir, args.output_dir)
    except Exception:
        print(f"Incomplete staging directory retained at {staging_dir}", file=sys.stderr)
        raise

    print(f"Records: {total:,}")
    print(f"Languages: {len(counts)}")
    print(f"Shards: {len(shard_records):,}")
    print(f"Manifest: {args.output_dir / 'shards_manifest.txt'}")


if __name__ == "__main__":
    main()
