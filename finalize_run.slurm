#!/bin/bash

#SBATCH --job-name=htrc_ner_finalize
#SBATCH -A r00124
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --cpus-per-task=1
#SBATCH --mem=2GB
#SBATCH --time=02:00:00
#SBATCH --partition=general
#SBATCH --mail-type=FAIL

set -euo pipefail

module load python
cd "$SLURM_SUBMIT_DIR"

: "${PENDING_DIR:?PENDING_DIR is required}"
: "${PENDING_RUN_ID:?PENDING_RUN_ID is required}"
: "${TASK_LOG_DIR:?TASK_LOG_DIR is required}"
: "${RUN_LOG_DIR:?RUN_LOG_DIR is required}"
: "${ARRAY_JOB_ID:?ARRAY_JOB_ID is required}"
: "${STATUS_DIR:?STATUS_DIR is required}"
: "${WAVE_TASK_COUNT:?WAVE_TASK_COUNT is required}"

finalization_status=0
WAVE_MODE="${WAVE_MODE:-0}"
DISPATCH_MODE="${DISPATCH_MODE:-lanes}"
WAVE_STRIDE="${WAVE_STRIDE:-1}"
WAVE_ATTEMPT="${WAVE_ATTEMPT:-1}"
MAX_WAVE_ATTEMPTS="${MAX_WAVE_ATTEMPTS:-1}"
PRIMARY_TASK_MEMORY="${PRIMARY_TASK_MEMORY:-${TASK_MEMORY:-32GB}}"
RETRY_TASK_MEMORY="${RETRY_TASK_MEMORY:-48GB}"

if [ "$WAVE_MODE" = "1" ]; then
    : "${WAVE_INDEX:?WAVE_INDEX is required}"
    : "${WAVE_COUNT:?WAVE_COUNT is required}"
    : "${CAMPAIGN_MANIFEST:?CAMPAIGN_MANIFEST is required}"
    : "${CAMPAIGN_PENDING_DIR:?CAMPAIGN_PENDING_DIR is required}"
    : "${CAMPAIGN_STATUS_DIR:?CAMPAIGN_STATUS_DIR is required}"
    WAVE_TAG=$(printf "wave_%04d" "$WAVE_INDEX")
    LOG_OUTPUT="$RUN_LOG_DIR/${WAVE_TAG}_slurm_${ARRAY_JOB_ID}.log"
    PENDING_OUTPUT="$CAMPAIGN_PENDING_DIR/waves/${WAVE_TAG}.tsv"
    STATUS_OUTPUT="$CAMPAIGN_STATUS_DIR/waves/${WAVE_TAG}.json"
    PENDING_REPORT="$CAMPAIGN_PENDING_DIR/attempts/${WAVE_TAG}_slurm_${ARRAY_JOB_ID}.tsv"
    STATUS_REPORT="$CAMPAIGN_STATUS_DIR/attempts/${WAVE_TAG}_slurm_${ARRAY_JOB_ID}.json"
    mkdir -p "$(dirname "$PENDING_REPORT")" "$(dirname "$STATUS_REPORT")"
else
    LOG_OUTPUT="$RUN_LOG_DIR/slurm_${ARRAY_JOB_ID}.log"
    PENDING_OUTPUT="$PENDING_DIR/pending_volumes.tsv"
    STATUS_OUTPUT="$STATUS_DIR/slurm_${ARRAY_JOB_ID}.json"
    PENDING_REPORT="$PENDING_OUTPUT"
    STATUS_REPORT="$STATUS_OUTPUT"
fi

if ! python3 scripts/consolidate_pending.py \
    --pending-dir "$PENDING_DIR" \
    --run-id "$PENDING_RUN_ID" \
    --output "$PENDING_REPORT" \
    --expected-shards "$WAVE_TASK_COUNT" \
    --delete-shards; then
    echo "Pending consolidation failed for array $ARRAY_JOB_ID" >&2
    finalization_status=1
fi

if ! python3 scripts/consolidate_status.py \
    --status-dir "$STATUS_DIR" \
    --run-id "$PENDING_RUN_ID" \
    --expected-tasks "$WAVE_TASK_COUNT" \
    --output "$STATUS_REPORT" \
    --delete-shards; then
    echo "Status consolidation failed for array $ARRAY_JOB_ID" >&2
    finalization_status=1
fi

if [ "$finalization_status" -eq 0 ] && [ "$WAVE_MODE" = "1" ]; then
    if ! python3 scripts/validate_wave_reports.py \
        --campaign-manifest "$CAMPAIGN_MANIFEST" \
        --wave-index "$WAVE_INDEX" \
        --pending "$PENDING_REPORT" \
        --status "$STATUS_REPORT"; then
        echo "Wave reconciliation failed for $WAVE_TAG" >&2
        finalization_status=1
    fi
fi

if [ "$finalization_status" -eq 0 ] && [ "$WAVE_MODE" = "1" ]; then
    if ! python3 scripts/publish_wave_reports.py \
        --staged-pending "$PENDING_REPORT" \
        --staged-status "$STATUS_REPORT" \
        --pending-output "$PENDING_OUTPUT" \
        --status-output "$STATUS_OUTPUT"; then
        echo "Wave report publication failed for $WAVE_TAG" >&2
        finalization_status=1
    fi
fi

if [ "$finalization_status" -eq 0 ]; then
    if ! timeout "${LOG_CONSOLIDATION_TIMEOUT:-30m}" \
        python3 scripts/consolidate_logs.py \
        --task-log-dir "$TASK_LOG_DIR" \
        --output "$LOG_OUTPUT" \
        --job-id "$ARRAY_JOB_ID" \
        --expected-logs "$WAVE_TASK_COUNT" \
        --delete-task-logs; then
        echo "Log consolidation was incomplete; status reports remain valid" >&2
    fi
fi

if [ "$finalization_status" -ne 0 ]; then
    if [ "$WAVE_MODE" = "1" ] && [ "$DISPATCH_MODE" = "lanes" ] && \
        [ "$WAVE_ATTEMPT" -lt "$MAX_WAVE_ATTEMPTS" ]; then
        export CAMPAIGN_FRESH_RUN=0
        export WAVE_ATTEMPT=$((WAVE_ATTEMPT + 1))
        export TASK_MEMORY="$RETRY_TASK_MEMORY"
        echo "Retrying $WAVE_TAG with checkpoints and $TASK_MEMORY memory" >&2
        bash submit_wave.sh "$WAVE_INDEX"
        exit 0
    fi
    exit "$finalization_status"
fi

if [ "$WAVE_MODE" = "1" ] && [ "$DISPATCH_MODE" = "lanes" ]; then
    NEXT_WAVE=$((WAVE_INDEX + WAVE_STRIDE))
    if [ "$NEXT_WAVE" -lt "$WAVE_COUNT" ]; then
        export WAVE_ATTEMPT=1
        export TASK_MEMORY="$PRIMARY_TASK_MEMORY"
        bash submit_wave.sh "$NEXT_WAVE"
    else
        python3 scripts/finalize_campaign_if_ready.py \
            --campaign-manifest "$CAMPAIGN_MANIFEST" \
            --pending-dir "$CAMPAIGN_PENDING_DIR" \
            --status-dir "$CAMPAIGN_STATUS_DIR" \
            --final-pending-output "$CAMPAIGN_FINAL_PENDING_OUTPUT"
    fi
fi
