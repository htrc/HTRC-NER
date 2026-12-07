#!/usr/bin/env python3
"""Append one wave submission to the campaign ledger under a file lock."""

from pathlib import Path
import argparse
import csv
import fcntl
import os


FIELDS = ("wave_index", "array_job_id", "finalizer_job_id")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--path", required=True, type=Path)
    parser.add_argument("--wave-index", required=True, type=int)
    parser.add_argument("--array-job-id", required=True)
    parser.add_argument("--finalizer-job-id", required=True)
    args = parser.parse_args()
    args.path.parent.mkdir(parents=True, exist_ok=True)
    with args.path.open("a+", encoding="utf-8", newline="") as output_file:
        fcntl.flock(output_file.fileno(), fcntl.LOCK_EX)
        output_file.seek(0, os.SEEK_END)
        writer = csv.writer(output_file, delimiter="\t", lineterminator="\n")
        writer.writerow(
            (args.wave_index, args.array_job_id, args.finalizer_job_id)
        )
        output_file.flush()
        os.fsync(output_file.fileno())


if __name__ == "__main__":
    main()
