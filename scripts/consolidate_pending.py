#!/usr/bin/env python3
"""Merge one SLURM run's pending shards into one final TSV."""

from __future__ import annotations

from pathlib import Path
import argparse
import csv
import os
import shutil
import uuid


PENDING_FIELDS = ("htid", "reason_code", "detail")


def consolidate_pending(
    pending_dir: Path,
    run_id: str,
    output_path: Path,
    expected_shards: int,
    delete_shards: bool,
) -> Path:
    run_dir = pending_dir / run_id
    paths = sorted(run_dir.glob("task_*.tsv"))
    if len(paths) != expected_shards:
        raise RuntimeError(
            f"Expected {expected_shards} pending shards in {run_dir}, found {len(paths)}"
        )
    records: dict[str, dict[str, str]] = {}
    for path in paths:
        with path.open("r", encoding="utf-8", newline="") as input_file:
            reader = csv.DictReader(input_file, delimiter="\t")
            if tuple(reader.fieldnames or ()) != PENDING_FIELDS:
                raise RuntimeError(f"Invalid pending header in {path}")
            for row in reader:
                htid = (row.get("htid") or "").strip()
                reason_code = (row.get("reason_code") or "").strip()
                if htid and reason_code:
                    records[htid] = {
                        "htid": htid,
                        "reason_code": reason_code,
                        "detail": row.get("detail") or "",
                    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = output_path.with_name(
        f"{output_path.name}.{os.getpid()}_{uuid.uuid4().hex[:8]}.tmp"
    )
    try:
        with temporary.open("w", encoding="utf-8", newline="") as output_file:
            writer = csv.DictWriter(
                output_file,
                fieldnames=PENDING_FIELDS,
                delimiter="\t",
                lineterminator="\n",
            )
            writer.writeheader()
            for htid in sorted(records):
                writer.writerow(records[htid])
            output_file.flush()
            os.fsync(output_file.fileno())
        os.replace(temporary, output_path)
    finally:
        temporary.unlink(missing_ok=True)
    if delete_shards:
        shutil.rmtree(run_dir)
    print(f"Consolidated {len(records):,} pending volume(s) into {output_path}")
    return output_path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pending-dir", required=True, type=Path)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--expected-shards", required=True, type=int)
    parser.add_argument("--delete-shards", action="store_true")
    args = parser.parse_args()
    consolidate_pending(
        args.pending_dir,
        args.run_id,
        args.output,
        args.expected_shards,
        args.delete_shards,
    )


if __name__ == "__main__":
    main()
