#!/usr/bin/env python3
"""Continuously refill a bounded SLURM queue with campaign waves."""

from __future__ import annotations

from pathlib import Path
import argparse
import csv
import fcntl
import json
import os
import pwd
import subprocess
import time


SUBMISSION_FIELDS = ["wave_index", "array_job_id", "finalizer_job_id"]
TERMINAL_STATES = {
    "BOOT_FAIL",
    "CANCELLED",
    "COMPLETED",
    "DEADLINE",
    "FAILED",
    "NODE_FAIL",
    "OUT_OF_MEMORY",
    "PREEMPTED",
    "REVOKED",
    "TIMEOUT",
}


def read_submissions(
    path: Path,
    wave_count: int,
) -> dict[int, list[dict[str, str]]]:
    submissions = {index: [] for index in range(wave_count)}
    with path.open("r", encoding="utf-8", newline="") as input_file:
        reader = csv.DictReader(input_file, delimiter="\t")
        if reader.fieldnames != SUBMISSION_FIELDS:
            raise RuntimeError(f"Unexpected submission header in {path}")
        for row in reader:
            wave_index = int(row["wave_index"])
            if wave_index not in submissions:
                raise RuntimeError(f"Out-of-range wave in {path}: {wave_index}")
            if not row["array_job_id"].isdigit():
                raise RuntimeError(f"Invalid array job ID in {path}: {row}")
            if not row["finalizer_job_id"].isdigit():
                raise RuntimeError(f"Invalid finalizer job ID in {path}: {row}")
            submissions[wave_index].append(row)
    return submissions


def active_jobs(user: str) -> tuple[set[str], int]:
    result = subprocess.run(
        ["squeue", "-r", "-h", "-u", user, "-o", "%i"],
        check=True,
        capture_output=True,
        text=True,
    )
    identifiers = {
        line.strip() for line in result.stdout.splitlines() if line.strip()
    }
    return identifiers, len(identifiers)


def active_campaign_tasks(
    active_ids: set[str],
    submissions: dict[int, list[dict[str, str]]],
) -> int:
    """Count active NER array elements submitted by this campaign."""
    array_ids = {
        attempt["array_job_id"]
        for attempts in submissions.values()
        for attempt in attempts
    }
    return sum(
        identifier == array_id or identifier.startswith(f"{array_id}_")
        for identifier in active_ids
        for array_id in array_ids
    )


def finalizer_state(job_id: str) -> str | None:
    result = subprocess.run(
        [
            "sacct",
            "-X",
            "-n",
            "-P",
            "-j",
            job_id,
            "--format=JobID,State",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    for line in result.stdout.splitlines():
        fields = line.split("|", 1)
        if len(fields) == 2 and fields[0] == job_id:
            state = fields[1].split()
            return state[0].split("+")[0] if state else None
    return None


def array_had_out_of_memory(job_id: str) -> bool:
    """Return whether any task in one array attempt exhausted its memory."""
    result = subprocess.run(
        [
            "sacct",
            "-X",
            "-n",
            "-P",
            "-j",
            job_id,
            "--format=JobIDRaw,State",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    for line in result.stdout.splitlines():
        fields = line.split("|", 1)
        if len(fields) != 2:
            continue
        raw_job_id, raw_state = fields
        if raw_job_id == job_id or raw_job_id.startswith(f"{job_id}_"):
            state_fields = raw_state.split()
            state = state_fields[0].split("+")[0] if state_fields else ""
            if state == "OUT_OF_MEMORY":
                return True
    return False


def wave_reports(pending_dir: Path, status_dir: Path) -> set[int]:
    pending_names = {
        path.name for path in (pending_dir / "waves").glob("wave_*.tsv")
    }
    status_names = {
        path.name for path in (status_dir / "waves").glob("wave_*.json")
    }
    return {
        int(name[5:-4])
        for name in pending_names
        if f"{name[:-4]}.json" in status_names
    }


def read_control_limit(
    path: Path,
    maximum: int,
    previous: int | None = None,
) -> int:
    try:
        value = int(path.read_text(encoding="utf-8").strip())
        if not 1 <= value <= maximum:
            raise ValueError(f"value must be between 1 and {maximum}")
        return value
    except (OSError, ValueError) as error:
        if previous is None:
            raise RuntimeError(f"Invalid campaign control file {path}: {error}")
        print(f"Control-file warning for {path}: {error}; retaining {previous}", flush=True)
        return previous


def create_submission_intent(
    path: Path,
    wave_index: int,
    prior_attempts: int,
) -> None:
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o640)
    with os.fdopen(descriptor, "w", encoding="utf-8") as output_file:
        json.dump(
            {"wave_index": wave_index, "prior_attempts": prior_attempts},
            output_file,
        )
        output_file.write("\n")
        output_file.flush()
        os.fsync(output_file.fileno())


def reconcile_submission_intent(
    path: Path,
    submissions: dict[int, list[dict[str, str]]],
) -> None:
    if not path.exists():
        return
    with path.open("r", encoding="utf-8") as input_file:
        intent = json.load(input_file)
    wave_index = int(intent["wave_index"])
    prior_attempts = int(intent["prior_attempts"])
    if len(submissions[wave_index]) == prior_attempts + 1:
        path.unlink()
        print(f"Recovered submission record for wave {wave_index}", flush=True)
        return
    raise RuntimeError(
        f"Ambiguous submission for wave {wave_index}. Check SLURM and {path} "
        "before restarting the dispatcher."
    )


def next_wave(
    waves: list[dict],
    submissions: dict[int, list[dict[str, str]]],
    completed: set[int],
    active_ids: set[str],
    terminal_seen: dict[int, float],
    max_attempts: int,
) -> tuple[int, int] | None:
    retry_candidate = None
    unresolved_terminal_state = False
    in_flight = False
    exhausted = []
    for wave in waves:
        wave_index = int(wave["wave_index"])
        if wave_index in completed:
            terminal_seen.pop(wave_index, None)
            continue
        attempts = submissions[wave_index]
        if not attempts:
            continue
        latest = attempts[-1]
        array_id = latest["array_job_id"]
        finalizer_id = latest["finalizer_job_id"]
        is_active = finalizer_id in active_ids or any(
            identifier == array_id or identifier.startswith(f"{array_id}_")
            for identifier in active_ids
        )
        if is_active:
            terminal_seen.pop(wave_index, None)
            in_flight = True
            continue
        state = finalizer_state(finalizer_id)
        if state not in TERMINAL_STATES:
            unresolved_terminal_state = True
            terminal_seen.pop(wave_index, None)
            in_flight = True
            continue
        first_seen = terminal_seen.setdefault(wave_index, time.monotonic())
        if time.monotonic() - first_seen < 120:
            in_flight = True
            continue
        if len(attempts) >= max_attempts:
            exhausted.append(wave_index)
        elif retry_candidate is None:
            retry_candidate = (wave_index, len(attempts) + 1)

    if unresolved_terminal_state:
        return None
    if retry_candidate is not None:
        return retry_candidate
    for wave in waves:
        wave_index = int(wave["wave_index"])
        if wave_index not in completed and not submissions[wave_index]:
            return wave_index, 1
    if exhausted and not in_flight:
        raise RuntimeError(
            f"Waves {exhausted} have incomplete reports after {max_attempts} attempts"
        )
    return None


def submit_wave(
    wave_index: int,
    attempt: int,
    submissions_path: Path,
    intent_path: Path,
    wave_count: int,
) -> dict[str, str]:
    before = read_submissions(submissions_path, wave_count)
    prior_attempts = len(before[wave_index])
    if attempt != prior_attempts + 1:
        raise RuntimeError(f"Submission attempt changed for wave {wave_index}")
    create_submission_intent(intent_path, wave_index, prior_attempts)

    environment = os.environ.copy()
    environment["CONTINUOUS_DISPATCHER"] = "1"
    environment["WAVE_ATTEMPT"] = str(attempt)
    if attempt > 1:
        wave_tag = f"wave_{wave_index:04d}"
        for report in (
            Path(environment["CAMPAIGN_PENDING_DIR"])
            / "waves"
            / f"{wave_tag}.tsv",
            Path(environment["CAMPAIGN_STATUS_DIR"])
            / "waves"
            / f"{wave_tag}.json",
        ):
            report.unlink(missing_ok=True)
        environment["CAMPAIGN_FRESH_RUN"] = "0"
        previous_array_id = before[wave_index][-1]["array_job_id"]
        if array_had_out_of_memory(previous_array_id):
            environment["TASK_MEMORY"] = environment["RETRY_TASK_MEMORY"]
            print(
                f"Wave {wave_index} retry uses {environment['TASK_MEMORY']} "
                f"because array {previous_array_id} reported OUT_OF_MEMORY",
                flush=True,
            )
        else:
            environment["TASK_MEMORY"] = environment["PRIMARY_TASK_MEMORY"]
            print(
                f"Wave {wave_index} retry keeps {environment['TASK_MEMORY']}; "
                "the prior array did not report OUT_OF_MEMORY",
                flush=True,
            )
    else:
        environment["TASK_MEMORY"] = environment["PRIMARY_TASK_MEMORY"]

    subprocess.run(
        ["bash", "submit_wave.sh", str(wave_index)],
        check=True,
        env=environment,
    )
    after = read_submissions(submissions_path, wave_count)
    if len(after[wave_index]) != prior_attempts + 1:
        raise RuntimeError(f"Wave {wave_index} lacks a submission ledger record")
    intent_path.unlink()
    return after[wave_index][-1]


def finalize_campaign(manifest: Path, pending_dir: Path, status_dir: Path) -> None:
    subprocess.run(
        [
            "python3",
            "scripts/finalize_campaign_if_ready.py",
            "--campaign-manifest",
            str(manifest),
            "--pending-dir",
            str(pending_dir),
            "--status-dir",
            str(status_dir),
            "--final-pending-output",
            os.environ["CAMPAIGN_FINAL_PENDING_OUTPUT"],
        ],
        check=True,
    )
    if not (status_dir / "campaign_summary.json").is_file():
        raise RuntimeError("Campaign finalization did not produce its summary")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--duration-seconds", required=True, type=int)
    args = parser.parse_args()

    with Path(os.environ["DISPATCH_CONFIG"]).open(
        "r",
        encoding="utf-8",
    ) as input_file:
        configuration = json.load(input_file)
    if configuration.get("DISPATCH_MODE") != "continuous":
        raise RuntimeError("Dispatch configuration is not continuous")
    for name, value in configuration.items():
        if not isinstance(value, str):
            raise RuntimeError(f"Invalid dispatch setting: {name}")
        os.environ[name] = value

    manifest = Path(os.environ["CAMPAIGN_MANIFEST"])
    control_dir = Path(os.environ["CAMPAIGN_CONTROL_DIR"])
    pending_dir = Path(os.environ["CAMPAIGN_PENDING_DIR"])
    status_dir = Path(os.environ["CAMPAIGN_STATUS_DIR"])
    submissions_path = control_dir / "submissions.tsv"
    intent_path = control_dir / "dispatch_intent.json"
    summary_path = status_dir / "campaign_summary.json"
    queue_budget_path = Path(os.environ["QUEUE_BUDGET_FILE"])
    worker_limit_path = Path(os.environ["MAX_CONCURRENT_TASKS_FILE"])
    maximum_queue_budget = int(os.environ["MAX_QUEUE_BUDGET"])
    maximum_worker_limit = int(os.environ["MAX_CONCURRENT_TASKS"])
    queue_budget = read_control_limit(queue_budget_path, maximum_queue_budget)
    worker_limit = read_control_limit(worker_limit_path, maximum_worker_limit)
    max_attempts = int(os.environ["MAX_WAVE_ATTEMPTS"])
    user = pwd.getpwuid(os.getuid()).pw_name

    with manifest.open("r", encoding="utf-8") as input_file:
        campaign = json.load(input_file)
    waves = campaign["waves"]
    wave_count = int(campaign["wave_count"])
    if not waves or len(waves) != wave_count:
        raise RuntimeError("Campaign manifest contains an invalid wave count")

    with (control_dir / "dispatcher.lock").open("a+") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        if summary_path.is_file():
            print(f"Campaign already complete: {summary_path}", flush=True)
            return
        submissions = read_submissions(submissions_path, wave_count)
        reconcile_submission_intent(intent_path, submissions)

        successor_command = [
            "sbatch",
            "--parsable",
            f"--dependency=afterok:{os.environ['SLURM_JOB_ID']}",
            "--export=ALL",
            f"--output={os.environ['RUN_LOG_DIR']}/dispatch_"
            f"{os.environ['CAMPAIGN_NAME']}_%j.log",
            "dispatch_campaign.slurm",
        ]
        qos = os.environ.get("SLURM_QOS", "").strip()
        if qos:
            successor_command.insert(2, f"--qos={qos}")
        successor = subprocess.run(
            successor_command,
            check=True,
            capture_output=True,
            text=True,
        )
        print(f"Dispatcher successor: {successor.stdout.strip()}", flush=True)

        deadline = time.monotonic() + args.duration_seconds
        terminal_seen: dict[int, float] = {}
        last_completed = -1
        last_heartbeat = 0.0
        while time.monotonic() < deadline:
            submissions = read_submissions(submissions_path, wave_count)
            reconcile_submission_intent(intent_path, submissions)
            completed = wave_reports(pending_dir, status_dir)
            if len(completed) != last_completed:
                print(
                    f"Completed waves: {len(completed)}/{wave_count}",
                    flush=True,
                )
                last_completed = len(completed)
            if len(completed) == wave_count:
                finalize_campaign(manifest, pending_dir, status_dir)
                return

            try:
                queue_budget = read_control_limit(
                    queue_budget_path,
                    maximum_queue_budget,
                    previous=queue_budget,
                )
                worker_limit = read_control_limit(
                    worker_limit_path,
                    maximum_worker_limit,
                    previous=worker_limit,
                )
                active_ids, active_count = active_jobs(user)
                active_workers = active_campaign_tasks(active_ids, submissions)
                candidate = next_wave(
                    waves,
                    submissions,
                    completed,
                    active_ids,
                    terminal_seen,
                    max_attempts,
                )
            except subprocess.CalledProcessError as error:
                print(f"SLURM status unavailable: {error}", flush=True)
                time.sleep(60)
                continue

            if time.monotonic() - last_heartbeat >= 900:
                print(
                    f"Dispatcher heartbeat: {len(completed)}/{wave_count} waves, "
                    f"{active_count}/{queue_budget} queued jobs, "
                    f"{active_workers}/{worker_limit} NER tasks",
                    flush=True,
                )
                last_heartbeat = time.monotonic()

            if candidate is not None:
                wave_index, attempt = candidate
                required_workers = int(waves[wave_index]["task_count"])
                required_slots = required_workers + 1
                if (
                    active_count + required_slots <= queue_budget
                    and active_workers + required_workers <= worker_limit
                ):
                    print(
                        f"Queue {active_count}/{queue_budget}; workers "
                        f"{active_workers}/{worker_limit}; submitting wave "
                        f"{wave_index} attempt {attempt}",
                        flush=True,
                    )
                    submit_wave(
                        wave_index,
                        attempt,
                        submissions_path,
                        intent_path,
                        wave_count,
                    )
                    time.sleep(30)
                    continue
            time.sleep(30)

        print("Dispatcher time window ended; successor will continue", flush=True)


if __name__ == "__main__":
    main()
