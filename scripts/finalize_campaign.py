#!/usr/bin/env python3
"""Create final campaign pending and completeness artifacts."""

from __future__ import annotations

from pathlib import Path
import argparse
import csv
import json
import os
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from htrc_ner.export import atomic_write_json


PENDING_FIELDS = ("htid", "reason_code", "detail")
COUNT_FIELDS = (
    "input_records",
    "attempted",
    "successful",
    "processed_new",
    "checkpointed",
    "pending",
)


def _write_pending(path: Path, records: dict[str, dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(
        f"{path.name}.{os.getpid()}_{uuid.uuid4().hex[:8]}.tmp"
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
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def finalize_campaign(
    campaign_manifest: Path,
    pending_dir: Path,
    status_dir: Path,
    final_pending_output: Path,
) -> None:
    with campaign_manifest.open("r", encoding="utf-8") as input_file:
        campaign = json.load(input_file)
    wave_count = int(campaign["wave_count"])
    pending_records: dict[str, dict[str, str]] = {}
    totals = {field: 0 for field in COUNT_FIELDS}
    total_task_count = 0
    total_task_seconds = 0.0
    for wave_index in range(wave_count):
        tag = f"wave_{wave_index:04d}"
        pending_path = pending_dir / "waves" / f"{tag}.tsv"
        status_path = status_dir / "waves" / f"{tag}.json"
        if not pending_path.is_file() or not status_path.is_file():
            raise RuntimeError(f"Missing finalized artifacts for {tag}")
        with pending_path.open("r", encoding="utf-8", newline="") as input_file:
            reader = csv.DictReader(input_file, delimiter="\t")
            if tuple(reader.fieldnames or ()) != PENDING_FIELDS:
                raise RuntimeError(f"Invalid pending header in {pending_path}")
            for row in reader:
                pending_records[row["htid"]] = row
        with status_path.open("r", encoding="utf-8") as input_file:
            status = json.load(input_file)
        total_task_count += int(status["task_count"])
        total_task_seconds += float(status["summed_task_elapsed_seconds"])
        for field in COUNT_FIELDS:
            totals[field] += int(status[field])

    expected = int(campaign["total_records"])
    if totals["attempted"] != expected:
        raise RuntimeError(
            f"Campaign expected {expected} records but attempted {totals['attempted']}"
        )
    if totals["successful"] + totals["pending"] != expected:
        raise RuntimeError("Campaign terminal counts do not match selected input")
    if len(pending_records) != totals["pending"]:
        raise RuntimeError("Consolidated pending records do not match task totals")

    _write_pending(final_pending_output, pending_records)
    atomic_write_json(
        status_dir / "campaign_summary.json",
        {
            "schema_version": "1.0",
            "campaign_manifest": str(campaign_manifest.resolve()),
            "wave_count": wave_count,
            "total_shards": int(campaign["total_shards"]),
            "total_records": expected,
            "task_count": total_task_count,
            **totals,
            "summed_task_elapsed_seconds": round(total_task_seconds, 3),
            "complete": True,
        },
    )
    print(
        f"Campaign complete: {totals['successful']:,} successful, "
        f"{totals['pending']:,} pending, {expected:,} total"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--campaign-manifest", required=True, type=Path)
    parser.add_argument("--pending-dir", required=True, type=Path)
    parser.add_argument("--status-dir", required=True, type=Path)
    parser.add_argument("--final-pending-output", required=True, type=Path)
    args = parser.parse_args()
    finalize_campaign(
        args.campaign_manifest,
        args.pending_dir,
        args.status_dir,
        args.final_pending_output,
    )


if __name__ == "__main__":
    main()
