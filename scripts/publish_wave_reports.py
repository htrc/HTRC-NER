#!/usr/bin/env python3
"""Publish one reconciled wave report pair without exposing invalid reports."""

from __future__ import annotations

from pathlib import Path
import argparse
import os


def _fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def publish_wave_reports(
    staged_pending: Path,
    staged_status: Path,
    pending_output: Path,
    status_output: Path,
) -> None:
    """Publish pending first and status second so only a valid pair is complete."""
    if not staged_pending.is_file() or not staged_status.is_file():
        raise RuntimeError("Both reconciled wave reports must exist before publication")

    pending_output.parent.mkdir(parents=True, exist_ok=True)
    status_output.parent.mkdir(parents=True, exist_ok=True)

    status_output.unlink(missing_ok=True)
    _fsync_directory(status_output.parent)
    os.replace(staged_pending, pending_output)
    _fsync_directory(pending_output.parent)
    try:
        os.replace(staged_status, status_output)
        _fsync_directory(status_output.parent)
    except Exception:
        pending_output.unlink(missing_ok=True)
        _fsync_directory(pending_output.parent)
        raise


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--staged-pending", required=True, type=Path)
    parser.add_argument("--staged-status", required=True, type=Path)
    parser.add_argument("--pending-output", required=True, type=Path)
    parser.add_argument("--status-output", required=True, type=Path)
    args = parser.parse_args()
    publish_wave_reports(
        args.staged_pending,
        args.staged_status,
        args.pending_output,
        args.status_output,
    )


if __name__ == "__main__":
    main()
