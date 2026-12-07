#!/bin/bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

: "${SHARD_MANIFEST:?Set SHARD_MANIFEST to the production shard manifest}"
SHARD_COUNTS="${SHARD_COUNTS:-$(dirname "$SHARD_MANIFEST")/shard_counts.tsv}"
RUN_ROOT="${RUN_ROOT:-outputs/current_campaign}"
CAMPAIGN_NAME="${CAMPAIGN_NAME:-production}"
DISPATCH_MODE="${DISPATCH_MODE:-continuous}"
WAVE_SIZE="${WAVE_SIZE:-80}"
QUEUE_BUDGET="${QUEUE_BUDGET:-500}"
MAX_QUEUE_BUDGET="${MAX_QUEUE_BUDGET:-500}"
MAX_CONCURRENT_TASKS="${MAX_CONCURRENT_TASKS:-480}"
CAMPAIGN_LANES="${CAMPAIGN_LANES:-1}"
TASK_CPUS="${TASK_CPUS:-4}"
TASK_MEMORY="${TASK_MEMORY:-32GB}"
RETRY_TASK_MEMORY="${RETRY_TASK_MEMORY:-48GB}"
MAX_WAVE_ATTEMPTS="${MAX_WAVE_ATTEMPTS:-2}"
CAMPAIGN_FRESH_RUN="${FRESH_RUN:-1}"
PROVENANCE_RUN_ID="${PROVENANCE_RUN_ID:-campaign_${CAMPAIGN_NAME}}"
STANZA_RESOURCES_DIR="${STANZA_RESOURCES_DIR:-/N/project/htrc/stanza_resources_1_15}"
EXPECTED_TOTAL_SHARDS="${EXPECTED_TOTAL_SHARDS:-43866}"
EXPECTED_TOTAL_RECORDS="${EXPECTED_TOTAL_RECORDS:-4386064}"
SLURM_QOS="${SLURM_QOS:-}"

if [[ ! "$CAMPAIGN_NAME" =~ ^[A-Za-z0-9._-]+$ ]]; then
    echo "CAMPAIGN_NAME contains unsupported characters" >&2
    exit 1
fi
if [ -n "$SLURM_QOS" ] && [[ ! "$SLURM_QOS" =~ ^[A-Za-z0-9._-]+$ ]]; then
    echo "SLURM_QOS contains unsupported characters" >&2
    exit 1
fi
if [ "$DISPATCH_MODE" != "continuous" ] && [ "$DISPATCH_MODE" != "lanes" ]; then
    echo "DISPATCH_MODE must be continuous or lanes" >&2
    exit 1
fi
if [ ! -f "$SHARD_MANIFEST" ] || [ ! -f "$SHARD_COUNTS" ]; then
    echo "Shard manifest or shard counts file is missing" >&2
    exit 1
fi
for value in "$WAVE_SIZE" "$QUEUE_BUDGET" "$MAX_QUEUE_BUDGET" \
    "$MAX_CONCURRENT_TASKS" "$CAMPAIGN_LANES" "$TASK_CPUS" \
    "$MAX_WAVE_ATTEMPTS" "$EXPECTED_TOTAL_SHARDS" \
    "$EXPECTED_TOTAL_RECORDS"; do
    if ! [[ "$value" =~ ^[1-9][0-9]*$ ]]; then
        echo "Campaign numeric settings must be positive integers" >&2
        exit 1
    fi
done
if [ "$WAVE_SIZE" -gt 999 ]; then
    echo "WAVE_SIZE cannot exceed 999" >&2
    exit 1
fi
if [ "$MAX_QUEUE_BUDGET" -gt 500 ] || [ "$QUEUE_BUDGET" -gt "$MAX_QUEUE_BUDGET" ]; then
    echo "QUEUE_BUDGET must not exceed the 500-job campaign ceiling" >&2
    exit 1
fi
if [ "$MAX_CONCURRENT_TASKS" -gt 480 ]; then
    echo "MAX_CONCURRENT_TASKS cannot exceed the 480-worker campaign ceiling" >&2
    exit 1
fi
if [ "$MAX_CONCURRENT_TASKS" -gt "$QUEUE_BUDGET" ]; then
    echo "MAX_CONCURRENT_TASKS cannot exceed QUEUE_BUDGET" >&2
    exit 1
fi
if [ "$DISPATCH_MODE" = "continuous" ]; then
    if [ "$CAMPAIGN_LANES" -ne 1 ]; then
        echo "Continuous dispatch requires CAMPAIGN_LANES=1" >&2
        exit 1
    fi
    if [ $((WAVE_SIZE + 2)) -gt "$QUEUE_BUDGET" ]; then
        echo "QUEUE_BUDGET must fit one wave, its finalizer, and the dispatcher" >&2
        exit 1
    fi
else
    if [ $((MAX_CONCURRENT_TASKS * CAMPAIGN_LANES)) -gt 999 ]; then
        echo "Combined lane concurrency cannot exceed 999" >&2
        exit 1
    fi
    if [ $((WAVE_SIZE * CAMPAIGN_LANES + CAMPAIGN_LANES)) -gt 1000 ]; then
        echo "Active lane arrays and finalizers cannot exceed 1,000 queued jobs" >&2
        exit 1
    fi
fi
if [ "$CAMPAIGN_FRESH_RUN" = "1" ] && [ -e "$RUN_ROOT" ]; then
    echo "Fresh campaign output already exists: $RUN_ROOT" >&2
    exit 1
fi

python3 - "$SHARD_MANIFEST" "$SHARD_COUNTS" "$EXPECTED_TOTAL_SHARDS" \
    "$EXPECTED_TOTAL_RECORDS" "$WAVE_SIZE" <<'PY'
import csv
import math
import sys

manifest_path, counts_path = sys.argv[1], sys.argv[2]
expected_shards = int(sys.argv[3])
expected_records = int(sys.argv[4])
wave_size = int(sys.argv[5])
with open(manifest_path, encoding="utf-8") as input_file:
    shard_count = sum(1 for line in input_file if line.strip())
with open(counts_path, encoding="utf-8", newline="") as input_file:
    reader = csv.DictReader(input_file, delimiter="\t")
    if not {"path", "record_count"}.issubset(reader.fieldnames or ()):
        raise SystemExit(f"Invalid shard-count header in {counts_path}")
    rows = list(reader)
record_count = sum(int(row["record_count"]) for row in rows)
if shard_count != expected_shards or len(rows) != expected_shards:
    raise SystemExit(
        f"Expected {expected_shards:,} shards; manifest has {shard_count:,} "
        f"and shard counts has {len(rows):,}"
    )
if record_count != expected_records:
    raise SystemExit(
        f"Expected {expected_records:,} records; found {record_count:,}"
    )
print(
    f"Verified production input: {expected_shards:,} shards, "
    f"{expected_records:,} records, {math.ceil(expected_shards / wave_size):,} waves"
)
PY

CAMPAIGN_CONTROL_DIR="$RUN_ROOT/control/$CAMPAIGN_NAME"
CAMPAIGN_PENDING_DIR="$RUN_ROOT/pending/campaigns/$CAMPAIGN_NAME"
CAMPAIGN_STATUS_DIR="$RUN_ROOT/status/campaigns/$CAMPAIGN_NAME"
RUN_LOG_DIR="$RUN_ROOT/logs"
WAVE_DIR="$CAMPAIGN_CONTROL_DIR/waves"
SUBMISSIONS_FILE="$CAMPAIGN_CONTROL_DIR/submissions.tsv"
CAMPAIGN_FINAL_PENDING_OUTPUT="$CAMPAIGN_PENDING_DIR/pending_volumes.tsv"
QUEUE_BUDGET_FILE="$CAMPAIGN_CONTROL_DIR/queue_budget"
MAX_CONCURRENT_TASKS_FILE="$CAMPAIGN_CONTROL_DIR/max_concurrent_tasks"

if [ -e "$SUBMISSIONS_FILE" ]; then
    echo "Campaign has already been submitted: $SUBMISSIONS_FILE" >&2
    exit 1
fi
mkdir -p "$CAMPAIGN_CONTROL_DIR" "$CAMPAIGN_PENDING_DIR/waves" \
    "$CAMPAIGN_STATUS_DIR/waves" "$RUN_LOG_DIR" "$RUN_ROOT/metadata"

python3 scripts/create_wave_manifests.py \
    --shard-manifest "$SHARD_MANIFEST" \
    --shard-counts "$SHARD_COUNTS" \
    --output-dir "$WAVE_DIR" \
    --wave-size "$WAVE_SIZE"

CAMPAIGN_MANIFEST="$WAVE_DIR/campaign_manifest.json"
python3 - "$CAMPAIGN_MANIFEST" "$EXPECTED_TOTAL_SHARDS" \
    "$EXPECTED_TOTAL_RECORDS" <<'PY'
import json
import math
import sys

with open(sys.argv[1], encoding="utf-8") as input_file:
    campaign = json.load(input_file)
expected_shards = int(sys.argv[2])
expected_records = int(sys.argv[3])
expected_waves = math.ceil(expected_shards / int(campaign["wave_size"]))
if int(campaign["total_shards"]) != expected_shards:
    raise SystemExit(
        f"Expected {expected_shards:,} shards; found {campaign['total_shards']:,}"
    )
if int(campaign["total_records"]) != expected_records:
    raise SystemExit(
        f"Expected {expected_records:,} records; found {campaign['total_records']:,}"
    )
if int(campaign["wave_count"]) != expected_waves:
    raise SystemExit(
        f"Expected {expected_waves:,} waves; found {campaign['wave_count']:,}"
    )
print(
    f"Verified production campaign: {expected_shards:,} shards, "
    f"{expected_records:,} records, {expected_waves:,} waves"
)
PY
printf "wave_index\tarray_job_id\tfinalizer_job_id\n" > "$SUBMISSIONS_FILE"
printf "%s\n" "$QUEUE_BUDGET" > "$QUEUE_BUDGET_FILE"
printf "%s\n" "$MAX_CONCURRENT_TASKS" > "$MAX_CONCURRENT_TASKS_FILE"
printf "%s\n" "$DISPATCH_MODE" > "$CAMPAIGN_CONTROL_DIR/dispatch_mode"

export RUN_ROOT RUN_LOG_DIR CAMPAIGN_MANIFEST CAMPAIGN_NAME DISPATCH_MODE
export STANZA_RESOURCES_DIR
export CAMPAIGN_CONTROL_DIR CAMPAIGN_PENDING_DIR CAMPAIGN_STATUS_DIR
export CAMPAIGN_FINAL_PENDING_OUTPUT PROVENANCE_RUN_ID
export QUEUE_BUDGET QUEUE_BUDGET_FILE MAX_QUEUE_BUDGET
export MAX_CONCURRENT_TASKS MAX_CONCURRENT_TASKS_FILE
export CAMPAIGN_LANES WAVE_STRIDE="$CAMPAIGN_LANES"
export TASK_CPUS TASK_MEMORY PRIMARY_TASK_MEMORY="$TASK_MEMORY"
export RETRY_TASK_MEMORY MAX_WAVE_ATTEMPTS CAMPAIGN_FRESH_RUN
export SHARD_COUNTS EXPECTED_TOTAL_SHARDS EXPECTED_TOTAL_RECORDS SLURM_QOS

PREFLIGHT_SBATCH_ARGS=(
    --parsable
    --export=ALL
    "--output=$RUN_LOG_DIR/preflight_${CAMPAIGN_NAME}_%j.log"
)
if [ -n "$SLURM_QOS" ]; then
    PREFLIGHT_SBATCH_ARGS+=("--qos=$SLURM_QOS")
fi
PREFLIGHT_SUBMISSION=$(sbatch \
    "${PREFLIGHT_SBATCH_ARGS[@]}" \
    preflight_production.slurm)
PREFLIGHT_JOB_ID=${PREFLIGHT_SUBMISSION%%;*}
printf "%s\n" "$PREFLIGHT_JOB_ID" > "$CAMPAIGN_CONTROL_DIR/preflight_job_id"
echo "Production preflight: $PREFLIGHT_JOB_ID"

if [ "$DISPATCH_MODE" = "continuous" ]; then
    DISPATCH_CONFIG="$CAMPAIGN_CONTROL_DIR/dispatch_config.json"
    export DISPATCH_CONFIG
    python3 - "$DISPATCH_CONFIG" <<'PY'
import json
import os
import sys

required = (
    "RUN_ROOT", "RUN_LOG_DIR", "CAMPAIGN_MANIFEST", "CAMPAIGN_NAME",
    "DISPATCH_MODE", "CAMPAIGN_CONTROL_DIR", "CAMPAIGN_PENDING_DIR",
    "CAMPAIGN_STATUS_DIR", "CAMPAIGN_FINAL_PENDING_OUTPUT",
    "PROVENANCE_RUN_ID", "QUEUE_BUDGET", "QUEUE_BUDGET_FILE",
    "MAX_QUEUE_BUDGET", "MAX_CONCURRENT_TASKS",
    "MAX_CONCURRENT_TASKS_FILE", "CAMPAIGN_LANES",
    "WAVE_STRIDE", "TASK_CPUS", "TASK_MEMORY", "PRIMARY_TASK_MEMORY",
    "RETRY_TASK_MEMORY", "MAX_WAVE_ATTEMPTS", "CAMPAIGN_FRESH_RUN",
)
optional = (
    "PAIRTREE_ROOT", "BIBFRAME_ROOT", "VENV_PATH",
    "STANZA_RESOURCES_DIR", "GZIP_LEVEL", "PAGE_BATCH_SIZE",
    "SLURM_QOS",
)
payload = {key: os.environ[key] for key in required}
payload.update({key: os.environ[key] for key in optional if key in os.environ})
path = sys.argv[1]
temporary = f"{path}.{os.getpid()}.tmp"
with open(temporary, "w", encoding="utf-8") as output:
    json.dump(payload, output, indent=2, sort_keys=True)
    output.write("\n")
    output.flush()
    os.fsync(output.fileno())
os.replace(temporary, path)
PY
    DISPATCH_SBATCH_ARGS=(
        --parsable
        "--dependency=afterok:$PREFLIGHT_JOB_ID"
        --export=ALL
        "--output=$RUN_LOG_DIR/dispatch_${CAMPAIGN_NAME}_%j.log"
    )
    if [ -n "$SLURM_QOS" ]; then
        DISPATCH_SBATCH_ARGS+=("--qos=$SLURM_QOS")
    fi
    DISPATCH_SUBMISSION=$(sbatch \
        "${DISPATCH_SBATCH_ARGS[@]}" \
        dispatch_campaign.slurm)
    echo "Continuous dispatcher: ${DISPATCH_SUBMISSION%%;*}"
    echo "Campaign $CAMPAIGN_NAME will keep refilling the queue budget"
    exit 0
fi

export WAVE_START_DEPENDENCY="$PREFLIGHT_JOB_ID"

WAVE_COUNT=$(python3 - "$CAMPAIGN_MANIFEST" <<'PY'
import json
import sys
with open(sys.argv[1], encoding="utf-8") as file:
    print(json.load(file)["wave_count"])
PY
)
INITIAL_LANES="$CAMPAIGN_LANES"
if [ "$WAVE_COUNT" -lt "$INITIAL_LANES" ]; then
    INITIAL_LANES="$WAVE_COUNT"
fi
for ((wave_index = 0; wave_index < INITIAL_LANES; wave_index++)); do
    bash submit_wave.sh "$wave_index"
done
echo "Lane campaign $CAMPAIGN_NAME submitted with $WAVE_COUNT wave(s)"
