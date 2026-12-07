#!/bin/bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

: "${SHARD_MANIFEST:?Set SHARD_MANIFEST to the production shard manifest}"
SHARD_COUNTS="${SHARD_COUNTS:-$(dirname "$SHARD_MANIFEST")/shard_counts.tsv}"
RUN_ROOT="${RUN_ROOT:-outputs/current_campaign}"
CAMPAIGN_NAME="${CAMPAIGN_NAME:-production}"
WAVE_SIZE="${WAVE_SIZE:-500}"
CAMPAIGN_LANES="${CAMPAIGN_LANES:-1}"
MAX_CONCURRENT_TASKS="${MAX_CONCURRENT_TASKS:-300}"
TASK_CPUS="${TASK_CPUS:-4}"
TASK_MEMORY="${TASK_MEMORY:-32GB}"
RETRY_TASK_MEMORY="${RETRY_TASK_MEMORY:-48GB}"
MAX_WAVE_ATTEMPTS="${MAX_WAVE_ATTEMPTS:-2}"
CAMPAIGN_FRESH_RUN="${FRESH_RUN:-1}"
PROVENANCE_RUN_ID="${PROVENANCE_RUN_ID:-campaign_${CAMPAIGN_NAME}}"

if [[ ! "$CAMPAIGN_NAME" =~ ^[A-Za-z0-9._-]+$ ]]; then
    echo "CAMPAIGN_NAME contains unsupported characters" >&2
    exit 1
fi
if [ ! -f "$SHARD_MANIFEST" ] || [ ! -f "$SHARD_COUNTS" ]; then
    echo "Shard manifest or shard counts file is missing" >&2
    exit 1
fi
for value in "$WAVE_SIZE" "$CAMPAIGN_LANES" "$MAX_CONCURRENT_TASKS" \
    "$TASK_CPUS" "$MAX_WAVE_ATTEMPTS"; do
    if ! [[ "$value" =~ ^[1-9][0-9]*$ ]]; then
        echo "Campaign numeric settings must be positive integers" >&2
        exit 1
    fi
done
if [ "$WAVE_SIZE" -gt 999 ]; then
    echo "WAVE_SIZE cannot exceed 999" >&2
    exit 1
fi
if [ $((MAX_CONCURRENT_TASKS * CAMPAIGN_LANES)) -gt 999 ]; then
    echo "Combined lane concurrency cannot exceed 999 queued array tasks" >&2
    exit 1
fi
if [ $((WAVE_SIZE * CAMPAIGN_LANES + CAMPAIGN_LANES)) -gt 1000 ]; then
    echo "Active lane arrays and finalizers cannot exceed 1,000 queued jobs" >&2
    exit 1
fi
if [ "$CAMPAIGN_FRESH_RUN" = "1" ] && [ -e "$RUN_ROOT" ]; then
    echo "Fresh campaign output already exists: $RUN_ROOT" >&2
    exit 1
fi

CAMPAIGN_CONTROL_DIR="$RUN_ROOT/control/$CAMPAIGN_NAME"
CAMPAIGN_PENDING_DIR="$RUN_ROOT/pending/campaigns/$CAMPAIGN_NAME"
CAMPAIGN_STATUS_DIR="$RUN_ROOT/status/campaigns/$CAMPAIGN_NAME"
RUN_LOG_DIR="$RUN_ROOT/logs"
WAVE_DIR="$CAMPAIGN_CONTROL_DIR/waves"
SUBMISSIONS_FILE="$CAMPAIGN_CONTROL_DIR/submissions.tsv"
CAMPAIGN_FINAL_PENDING_OUTPUT="$CAMPAIGN_PENDING_DIR/pending_volumes.tsv"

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
printf "wave_index\tarray_job_id\tfinalizer_job_id\n" > "$SUBMISSIONS_FILE"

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

export RUN_ROOT RUN_LOG_DIR CAMPAIGN_MANIFEST CAMPAIGN_NAME
export CAMPAIGN_CONTROL_DIR CAMPAIGN_PENDING_DIR CAMPAIGN_STATUS_DIR
export CAMPAIGN_FINAL_PENDING_OUTPUT PROVENANCE_RUN_ID
export MAX_CONCURRENT_TASKS CAMPAIGN_LANES WAVE_STRIDE="$CAMPAIGN_LANES"
export TASK_CPUS TASK_MEMORY PRIMARY_TASK_MEMORY="$TASK_MEMORY"
export RETRY_TASK_MEMORY MAX_WAVE_ATTEMPTS CAMPAIGN_FRESH_RUN

for ((wave_index = 0; wave_index < INITIAL_LANES; wave_index++)); do
    bash submit_wave.sh "$wave_index"
done

echo "Campaign $CAMPAIGN_NAME submitted with $WAVE_COUNT wave(s)"
