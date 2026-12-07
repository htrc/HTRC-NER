#!/bin/bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

WAVE_INDEX="${1:?Usage: submit_wave.sh WAVE_INDEX}"
: "${CAMPAIGN_MANIFEST:?CAMPAIGN_MANIFEST is required}"
: "${RUN_ROOT:?RUN_ROOT is required}"
: "${CAMPAIGN_NAME:?CAMPAIGN_NAME is required}"
: "${CAMPAIGN_CONTROL_DIR:?CAMPAIGN_CONTROL_DIR is required}"
: "${CAMPAIGN_PENDING_DIR:?CAMPAIGN_PENDING_DIR is required}"
: "${CAMPAIGN_STATUS_DIR:?CAMPAIGN_STATUS_DIR is required}"
: "${PROVENANCE_RUN_ID:?PROVENANCE_RUN_ID is required}"

MAX_CONCURRENT_TASKS="${MAX_CONCURRENT_TASKS:-300}"
DISPATCH_MODE="${DISPATCH_MODE:-lanes}"
TASK_CPUS="${TASK_CPUS:-4}"
TASK_MEMORY="${TASK_MEMORY:-32GB}"
PRIMARY_TASK_MEMORY="${PRIMARY_TASK_MEMORY:-$TASK_MEMORY}"
RETRY_TASK_MEMORY="${RETRY_TASK_MEMORY:-48GB}"
CAMPAIGN_FRESH_RUN="${CAMPAIGN_FRESH_RUN:-0}"
WAVE_STRIDE="${WAVE_STRIDE:-1}"
CAMPAIGN_LANES="${CAMPAIGN_LANES:-$WAVE_STRIDE}"
WAVE_ATTEMPT="${WAVE_ATTEMPT:-1}"
MAX_WAVE_ATTEMPTS="${MAX_WAVE_ATTEMPTS:-2}"
PENDING_DIR="${PENDING_DIR:-$RUN_ROOT/pending}"
STATUS_DIR="${STATUS_DIR:-$RUN_ROOT/status}"
RUN_LOG_DIR="${RUN_LOG_DIR:-$RUN_ROOT/logs}"
CAMPAIGN_FINAL_PENDING_OUTPUT="${CAMPAIGN_FINAL_PENDING_OUTPUT:-$CAMPAIGN_PENDING_DIR/pending_volumes.tsv}"
SLURM_QOS="${SLURM_QOS:-}"
WAVE_START_DEPENDENCY="${WAVE_START_DEPENDENCY:-}"

if [ "$DISPATCH_MODE" != "continuous" ] && [ "$DISPATCH_MODE" != "lanes" ]; then
    echo "DISPATCH_MODE must be continuous or lanes" >&2
    exit 1
fi
if [ "$DISPATCH_MODE" = "continuous" ] && [ "${CONTINUOUS_DISPATCHER:-0}" != "1" ]; then
    echo "Continuous waves must be submitted by the campaign dispatcher" >&2
    exit 1
fi

IFS=$'\t' read -r WAVE_MANIFEST WAVE_COUNT WAVE_TASK_COUNT < <(
    python3 - "$CAMPAIGN_MANIFEST" "$WAVE_INDEX" <<'PY'
import json
import sys
with open(sys.argv[1], encoding="utf-8") as file:
    campaign = json.load(file)
index = int(sys.argv[2])
if not 0 <= index < campaign["wave_count"]:
    raise SystemExit(f"Wave index out of range: {index}")
wave = campaign["waves"][index]
print(wave["manifest"], campaign["wave_count"], wave["task_count"], sep="\t")
PY
)

WAVE_TAG=$(printf "wave_%04d" "$WAVE_INDEX")
TASK_LOG_DIR="$RUN_LOG_DIR/tasks/$WAVE_TAG"
mkdir -p "$TASK_LOG_DIR" "$PENDING_DIR" "$STATUS_DIR" \
    "$CAMPAIGN_PENDING_DIR/waves" "$CAMPAIGN_STATUS_DIR/waves"

ARRAY_MAX=$((WAVE_TASK_COUNT - 1))
if [ "$DISPATCH_MODE" = "continuous" ]; then
    ARRAY_SPEC="0-${ARRAY_MAX}"
else
    CONCURRENCY="$MAX_CONCURRENT_TASKS"
    if [ "$WAVE_TASK_COUNT" -lt "$CONCURRENCY" ]; then
        CONCURRENCY="$WAVE_TASK_COUNT"
    fi
    ARRAY_SPEC="0-${ARRAY_MAX}%${CONCURRENCY}"
fi
WRITE_PROVENANCE=0
if [ "$WAVE_INDEX" -eq 0 ]; then
    WRITE_PROVENANCE=1
fi

ARRAY_SBATCH_ARGS=(
    --parsable
    --nodes=1
    --ntasks=1
    "--cpus-per-task=$TASK_CPUS"
    "--mem=$TASK_MEMORY"
    --export=ALL
    "--output=$TASK_LOG_DIR/task_%A_%a.log"
    "--array=$ARRAY_SPEC"
)
if [ -n "$SLURM_QOS" ]; then
    if [[ ! "$SLURM_QOS" =~ ^[A-Za-z0-9._-]+$ ]]; then
        echo "SLURM_QOS contains unsupported characters" >&2
        exit 1
    fi
    ARRAY_SBATCH_ARGS+=("--qos=$SLURM_QOS")
fi
if [ -n "$WAVE_START_DEPENDENCY" ]; then
    ARRAY_SBATCH_ARGS+=("--dependency=afterok:$WAVE_START_DEPENDENCY")
fi

export SHARD_MANIFEST="$WAVE_MANIFEST" INPUT_MODE=sharded
export FRESH_RUN="$CAMPAIGN_FRESH_RUN" RUN_ROOT PENDING_DIR STATUS_DIR
export PROVENANCE_RUN_ID WRITE_PROVENANCE

echo "Submitting $WAVE_TAG attempt $WAVE_ATTEMPT/$MAX_WAVE_ATTEMPTS"
ARRAY_SUBMISSION=$(sbatch "${ARRAY_SBATCH_ARGS[@]}" submit_bigred.slurm)
ARRAY_JOB_ID=${ARRAY_SUBMISSION%%;*}

export WAVE_MODE=1 DISPATCH_MODE WAVE_INDEX WAVE_COUNT WAVE_TASK_COUNT WAVE_STRIDE
export CAMPAIGN_LANES WAVE_ATTEMPT MAX_WAVE_ATTEMPTS
export CAMPAIGN_NAME CAMPAIGN_CONTROL_DIR CAMPAIGN_PENDING_DIR
export CAMPAIGN_STATUS_DIR CAMPAIGN_MANIFEST CAMPAIGN_FINAL_PENDING_OUTPUT
export CAMPAIGN_FRESH_RUN MAX_CONCURRENT_TASKS TASK_CPUS TASK_MEMORY
export PRIMARY_TASK_MEMORY RETRY_TASK_MEMORY TASK_LOG_DIR RUN_LOG_DIR
export ARRAY_JOB_ID PENDING_RUN_ID="slurm_$ARRAY_JOB_ID"

FINALIZER_SBATCH_ARGS=(
    --parsable
    "--dependency=afterany:$ARRAY_JOB_ID"
    --export=ALL
    "--output=$RUN_LOG_DIR/finalize_${WAVE_TAG}_%j.log"
)
if [ -n "$SLURM_QOS" ]; then
    FINALIZER_SBATCH_ARGS+=("--qos=$SLURM_QOS")
fi
FINALIZER_SUBMISSION=$(sbatch \
    "${FINALIZER_SBATCH_ARGS[@]}" \
    finalize_run.slurm)
FINALIZER_JOB_ID=${FINALIZER_SUBMISSION%%;*}

python3 scripts/record_submission.py \
    --path "$CAMPAIGN_CONTROL_DIR/submissions.tsv" \
    --wave-index "$WAVE_INDEX" \
    --array-job-id "$ARRAY_JOB_ID" \
    --finalizer-job-id "$FINALIZER_JOB_ID"

echo "Array job: $ARRAY_JOB_ID"
echo "Wave finalizer: $FINALIZER_JOB_ID"
