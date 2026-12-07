#!/usr/bin/env python3
"""Combine one wave's task logs into a single ordered log file."""

from pathlib import Path
import argparse
import os
import shutil
import uuid


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task-log-dir", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--job-id", required=True)
    parser.add_argument("--expected-logs", required=True, type=int)
    parser.add_argument("--delete-task-logs", action="store_true")
    args = parser.parse_args()
    paths = sorted(args.task_log_dir.glob(f"task_{args.job_id}_*.log"))
    if len(paths) != args.expected_logs:
        raise RuntimeError(
            f"Expected {args.expected_logs} task logs, found {len(paths)}"
        )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = args.output.with_name(
        f"{args.output.name}.{os.getpid()}_{uuid.uuid4().hex[:8]}.tmp"
    )
    try:
        with temporary.open("wb") as output_file:
            for path in paths:
                output_file.write(f"===== {path.name} =====\n".encode("utf-8"))
                with path.open("rb") as input_file:
                    shutil.copyfileobj(input_file, output_file)
                output_file.write(b"\n")
            output_file.flush()
            os.fsync(output_file.fileno())
        os.replace(temporary, args.output)
    finally:
        temporary.unlink(missing_ok=True)
    if args.delete_task_logs:
        shutil.rmtree(args.task_log_dir)


if __name__ == "__main__":
    main()
