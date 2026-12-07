#!/bin/bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

: "${SHARD_MANIFEST:?Set SHARD_MANIFEST to a language-shard manifest}"

RUN_ROOT="${RUN_ROOT:-outputs/current_run}"
PENDING_DIR="${PENDING_DIR:-$RUN_ROOT/pending}"
STATUS_DIR="${STATUS_DIR:-$RUN_ROOT/status}"
RUN_LOG_DIR="${RUN_LOG_DIR:-$RUN_ROOT/logs}"
TASK_LOG_DIR="${TASK_LOG_DIR:-$RUN_LOG_DIR/tasks}"
TASK_CPUS="${TASK_CPUS:-4}"
TASK_MEMORY="${TASK_MEMORY:-32GB}"
MAX_CONCURRENT_TASKS="${MAX_CONCURRENT_TASKS:-300}"
SLURM_QOS="${SLURM_QOS:-}"

if [ ! -f "$SHARD_MANIFEST" ]; then
    echo "Shard manifest not found: $SHARD_MANIFEST" >&2
    exit 1
fi
if ! [[ "$TASK_CPUS" =~ ^[1-9][0-9]*$ ]]; then
    echo "TASK_CPUS must be a positive integer" >&2
    exit 1
fi
if ! [[ "$MAX_CONCURRENT_TASKS" =~ ^[1-9][0-9]*$ ]]; then
    echo "MAX_CONCURRENT_TASKS must be a positive integer" >&2
    exit 1
fi
if [ -n "$SLURM_QOS" ] && [[ ! "$SLURM_QOS" =~ ^[A-Za-z0-9._-]+$ ]]; then
    echo "SLURM_QOS contains unsupported characters" >&2
    exit 1
fi

TASK_COUNT=$(awk 'NF {count++} END {print count+0}' "$SHARD_MANIFEST")
if [ "$TASK_COUNT" -eq 0 ]; then
    echo "Shard manifest is empty: $SHARD_MANIFEST" >&2
    exit 1
fi
CONCURRENCY="$MAX_CONCURRENT_TASKS"
if [ "$TASK_COUNT" -lt "$CONCURRENCY" ]; then
    CONCURRENCY="$TASK_COUNT"
fi

if [ "${FRESH_RUN:-0}" = "1" ] && [ -e "$RUN_ROOT" ]; then
    echo "Fresh-run output already exists: $RUN_ROOT" >&2
    exit 1
fi

mkdir -p "$TASK_LOG_DIR" "$PENDING_DIR" "$STATUS_DIR"
ARRAY_MAX=$((TASK_COUNT - 1))
export SHARD_MANIFEST INPUT_MODE=sharded RUN_ROOT PENDING_DIR STATUS_DIR
export FRESH_RUN="${FRESH_RUN:-0}"
export SLURM_QOS

ARRAY_SBATCH_ARGS=(
    --parsable
    --nodes=1
    --ntasks=1
    "--cpus-per-task=$TASK_CPUS"
    "--mem=$TASK_MEMORY"
    --export=ALL
    "--output=$TASK_LOG_DIR/task_%A_%a.log"
    "--array=0-${ARRAY_MAX}%${CONCURRENCY}"
)
if [ -n "$SLURM_QOS" ]; then
    ARRAY_SBATCH_ARGS+=("--qos=$SLURM_QOS")
fi

echo "Submitting $TASK_COUNT language shard(s), concurrency $CONCURRENCY"
ARRAY_SUBMISSION=$(sbatch "${ARRAY_SBATCH_ARGS[@]}" submit_bigred.slurm)
ARRAY_JOB_ID=${ARRAY_SUBMISSION%%;*}

export WAVE_MODE=0 PENDING_RUN_ID="slurm_$ARRAY_JOB_ID"
export TASK_LOG_DIR RUN_LOG_DIR ARRAY_JOB_ID WAVE_TASK_COUNT="$TASK_COUNT"
FINALIZER_SBATCH_ARGS=(
    --parsable
    "--dependency=afterany:$ARRAY_JOB_ID"
    --export=ALL
    "--output=$RUN_LOG_DIR/finalize_%j.log"
)
if [ -n "$SLURM_QOS" ]; then
    FINALIZER_SBATCH_ARGS+=("--qos=$SLURM_QOS")
fi
FINALIZER_SUBMISSION=$(sbatch \
    "${FINALIZER_SBATCH_ARGS[@]}" \
    finalize_run.slurm)
FINALIZER_JOB_ID=${FINALIZER_SUBMISSION%%;*}

echo "Array job: $ARRAY_JOB_ID"
echo "Finalizer job: $FINALIZER_JOB_ID"
echo "Monitor with: squeue -u $USER"
