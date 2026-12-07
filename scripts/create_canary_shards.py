#!/usr/bin/env python3
"""Create a small nine-language canary from validated production shards."""

from __future__ import annotations

from pathlib import Path
import argparse
import csv
import os
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from htrc_ner.language import canonicalize_language
from htrc_ner.model_registry import PRODUCTION_NER_MODELS


SHARD_HEADER = ("htid", "language", "zip_size_bytes")


def create_canary_shards(
    shard_counts_path: Path,
    output_dir: Path,
    volumes_per_language: int,
) -> None:
    if output_dir.exists():
        raise RuntimeError(f"Canary output already exists: {output_dir}")
    expected_languages = {model.marc_codes[0] for model in PRODUCTION_NER_MODELS}
    source_by_language: dict[str, Path] = {}
    with shard_counts_path.open("r", encoding="utf-8", newline="") as input_file:
        reader = csv.DictReader(input_file, delimiter="\t")
        required = {"path", "language", "record_count"}
        if not required.issubset(reader.fieldnames or ()):
            raise RuntimeError(f"Invalid shard-count header in {shard_counts_path}")
        for row in reader:
            language = canonicalize_language(row["language"])
            if language in expected_languages and language not in source_by_language:
                source_by_language[language] = Path(row["path"])
    missing = sorted(expected_languages - set(source_by_language))
    if missing:
        raise RuntimeError(f"No production shard found for: {', '.join(missing)}")

    staging = output_dir.with_name(f".{output_dir.name}.staging_{os.getpid()}")
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    records = []
    try:
        for language in sorted(expected_languages):
            source = source_by_language[language]
            if not source.is_file():
                raise RuntimeError(f"Canary source shard does not exist: {source}")
            final_path = output_dir / f"{language}_canary.tsv"
            staging_path = staging / final_path.name
            selected = []
            with source.open("r", encoding="utf-8", newline="") as input_file:
                reader = csv.DictReader(input_file, delimiter="\t")
                if tuple(reader.fieldnames or ()) != SHARD_HEADER:
                    raise RuntimeError(f"Invalid shard header in {source}")
                for row in reader:
                    if canonicalize_language(row["language"]) != language:
                        raise RuntimeError(f"Mixed language source shard: {source}")
                    selected.append(row)
                    if len(selected) == volumes_per_language:
                        break
            if len(selected) != volumes_per_language:
                raise RuntimeError(
                    f"Canary source {source} contains only {len(selected)} records"
                )
            with staging_path.open("w", encoding="utf-8", newline="") as output_file:
                writer = csv.DictWriter(
                    output_file,
                    fieldnames=SHARD_HEADER,
                    delimiter="\t",
                    lineterminator="\n",
                )
                writer.writeheader()
                writer.writerows(selected)
            records.append((final_path.resolve(), language, len(selected)))

        with (staging / "shards_manifest.txt").open(
            "w",
            encoding="utf-8",
        ) as output_file:
            output_file.writelines(f"{path}\n" for path, _, _ in records)
        with (staging / "shard_counts.tsv").open(
            "w",
            encoding="utf-8",
            newline="",
        ) as output_file:
            writer = csv.writer(output_file, delimiter="\t", lineterminator="\n")
            writer.writerow(("path", "language", "record_count"))
            writer.writerows(records)
        os.replace(staging, output_dir)
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    print(
        f"Created {len(records)} canary shards with "
        f"{volumes_per_language} volume(s) per language at {output_dir}"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--shard-counts", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--volumes-per-language", type=int, default=2)
    args = parser.parse_args()
    if args.volumes_per_language <= 0:
        raise SystemExit("--volumes-per-language must be positive")
    create_canary_shards(
        args.shard_counts,
        args.output_dir,
        args.volumes_per_language,
    )


if __name__ == "__main__":
    main()
