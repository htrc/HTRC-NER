#!/usr/bin/env python3
"""Reconcile one finalized wave's pending rows and status totals."""

from __future__ import annotations

from pathlib import Path
import argparse
import csv
import json


PENDING_FIELDS = ("htid", "reason_code", "detail")


def validate_wave_reports(
    campaign_manifest: Path,
    wave_index: int,
    pending_path: Path,
    status_path: Path,
) -> None:
    with campaign_manifest.open("r", encoding="utf-8") as input_file:
        campaign = json.load(input_file)
    if not 0 <= wave_index < int(campaign["wave_count"]):
        raise RuntimeError(f"Wave index is out of range: {wave_index}")
    wave = campaign["waves"][wave_index]
    expected_records = int(wave["record_count"])
    expected_tasks = int(wave["task_count"])

    with status_path.open("r", encoding="utf-8") as input_file:
        status = json.load(input_file)
    task_count = int(status["task_count"])
    input_records = int(status["input_records"])
    attempted = int(status["attempted"])
    successful = int(status["successful"])
    processed_new = int(status["processed_new"])
    checkpointed = int(status["checkpointed"])
    pending = int(status["pending"])

    if task_count != expected_tasks:
        raise RuntimeError(
            f"Wave {wave_index} expected {expected_tasks} tasks; found {task_count}"
        )
    if input_records != expected_records:
        raise RuntimeError(
            f"Wave {wave_index} expected {expected_records} records; "
            f"status reports {input_records}"
        )
    if attempted != input_records or attempted != successful + pending:
        raise RuntimeError(f"Wave {wave_index} has inconsistent terminal totals")
    if successful != processed_new + checkpointed:
        raise RuntimeError(f"Wave {wave_index} has inconsistent success totals")

    pending_htids: set[str] = set()
    with pending_path.open("r", encoding="utf-8", newline="") as input_file:
        reader = csv.DictReader(input_file, delimiter="\t")
        if tuple(reader.fieldnames or ()) != PENDING_FIELDS:
            raise RuntimeError(f"Invalid pending header in {pending_path}")
        for row in reader:
            htid = (row.get("htid") or "").strip()
            reason_code = (row.get("reason_code") or "").strip()
            if not htid or not reason_code:
                raise RuntimeError(f"Invalid pending row in {pending_path}")
            if htid in pending_htids:
                raise RuntimeError(f"Duplicate pending HTID in {pending_path}: {htid}")
            pending_htids.add(htid)
    if len(pending_htids) != pending:
        raise RuntimeError(
            f"Wave {wave_index} reports {pending} pending records but contains "
            f"{len(pending_htids)} pending rows"
        )
    print(
        f"Validated wave {wave_index}: {attempted:,} attempted, "
        f"{successful:,} successful, {pending:,} pending"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--campaign-manifest", required=True, type=Path)
    parser.add_argument("--wave-index", required=True, type=int)
    parser.add_argument("--pending", required=True, type=Path)
    parser.add_argument("--status", required=True, type=Path)
    args = parser.parse_args()
    validate_wave_reports(
        args.campaign_manifest,
        args.wave_index,
        args.pending,
        args.status,
    )


if __name__ == "__main__":
    main()
