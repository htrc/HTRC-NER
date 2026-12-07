#!/usr/bin/env python3
"""Prepare small, deterministic entity samples for human language review."""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
import argparse
import csv
import gzip
import hashlib
import random

from htrc_ner.io import pairtree_encode


REVIEW_FIELDS = (
    "language",
    "htid",
    "ner_backend",
    "ner_corpus",
    "ner_model",
    "entity_rows",
    "source_output",
    "review_sample",
    "decision",
    "limitations",
    "reviewer",
    "reviewed_on",
)
ENTITY_OUTPUT_HEADER = ("page_seq", "entity", "type")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--results-dir",
        required=True,
        type=Path,
        help="Directory containing task result CSV files.",
    )
    parser.add_argument("--review-dir", required=True, type=Path)
    parser.add_argument("--volumes-per-language", type=int, default=3)
    parser.add_argument("--mentions-per-volume", type=int, default=200)
    return parser.parse_args()


def read_completed_results(results_dir: Path) -> list[dict[str, str]]:
    rows = []
    for result_path in sorted(results_dir.rglob("*.csv")):
        with result_path.open("r", encoding="utf-8", newline="") as input_file:
            for row in csv.DictReader(input_file):
                if row.get("status") != "completed":
                    continue
                if not row.get("language") or not row.get("output_file"):
                    continue
                rows.append(row)
    return rows


def select_representative_volumes(
    rows: list[dict[str, str]],
    limit: int,
) -> list[dict[str, str]]:
    if limit <= 0:
        raise ValueError("--volumes-per-language must be positive.")
    ordered = sorted(
        rows,
        key=lambda row: (int(row.get("entity_rows") or 0), row["htid"]),
    )
    if len(ordered) <= limit:
        return ordered
    if limit == 1:
        return [ordered[len(ordered) // 2]]

    indexes = {
        round(index * (len(ordered) - 1) / (limit - 1))
        for index in range(limit)
    }
    return [ordered[index] for index in sorted(indexes)]


def sample_entity_rows(
    source_path: Path,
    htid: str,
    limit: int,
) -> tuple[list[str], list[list[str]]]:
    if limit <= 0:
        raise ValueError("--mentions-per-volume must be positive.")
    opener = gzip.open if source_path.name.endswith(".gz") else open
    with opener(source_path, "rt", encoding="utf-8", newline="") as input_file:
        reader = csv.reader(input_file, delimiter="\t")
        header = next(reader, [])
        if tuple(header) != ENTITY_OUTPUT_HEADER:
            raise ValueError(
                f"Unexpected entity schema in {source_path}: {header}"
            )
        rows = list(reader)

    seed = int.from_bytes(
        hashlib.sha256(htid.encode("utf-8")).digest()[:8],
        "big",
    )
    if len(rows) > limit:
        rows = random.Random(seed).sample(rows, limit)
    return header, rows


def write_review_sample(
    destination: Path,
    header: list[str],
    rows: list[list[str]],
) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", encoding="utf-8", newline="") as output_file:
        writer = csv.writer(output_file, delimiter="\t", lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def write_review_manifest(
    path: Path,
    rows: list[dict[str, str]],
) -> None:
    with path.open("w", encoding="utf-8", newline="") as output_file:
        writer = csv.DictWriter(
            output_file,
            fieldnames=REVIEW_FIELDS,
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    args = parse_args()
    completed = read_completed_results(args.results_dir)
    if not completed:
        raise SystemExit(f"No completed volume results found under {args.results_dir}.")

    by_language = defaultdict(list)
    for row in completed:
        by_language[row["language"]].append(row)

    args.review_dir.mkdir(parents=True, exist_ok=True)
    manifest_rows = []
    for language in sorted(by_language):
        selected = select_representative_volumes(
            by_language[language],
            args.volumes_per_language,
        )
        for row in selected:
            source_path = Path(row["output_file"])
            if not source_path.is_file():
                raise SystemExit(f"Entity output does not exist: {source_path}")
            safe_htid = pairtree_encode(row["htid"])
            sample_path = args.review_dir / language / f"{safe_htid}.review.tsv"
            header, entity_rows = sample_entity_rows(
                source_path,
                row["htid"],
                args.mentions_per_volume,
            )
            write_review_sample(sample_path, header, entity_rows)
            manifest_rows.append(
                {
                    "language": language,
                    "htid": row["htid"],
                    "ner_backend": row.get("ner_backend", ""),
                    "ner_corpus": row.get("ner_corpus", ""),
                    "ner_model": row.get("ner_model", ""),
                    "entity_rows": row.get("entity_rows", ""),
                    "source_output": str(source_path),
                    "review_sample": str(sample_path),
                    "decision": "",
                    "limitations": "",
                    "reviewer": "",
                    "reviewed_on": "",
                }
            )

    write_review_manifest(args.review_dir / "review_manifest.csv", manifest_rows)
    print(
        f"Prepared {len(manifest_rows)} volume samples across "
        f"{len(by_language)} language(s) in {args.review_dir}."
    )


if __name__ == "__main__":
    main()
