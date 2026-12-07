#!/bin/bash

#SBATCH --job-name=htrc_ner
#SBATCH -A r00124
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --cpus-per-task=4
#SBATCH --mem=32GB
#SBATCH --time=1-00:00:00
#SBATCH --partition=general
#SBATCH --mail-type=END,FAIL

set -euo pipefail

echo "=========================================================="
echo "Job start: $(date)"
echo "Node: ${SLURMD_NODENAME:-unknown}"
echo "=========================================================="

module load python
VENV_PATH="${VENV_PATH:-/N/project/htrc/venvs/htrc-ner-stanza}"
source "$VENV_PATH/bin/activate"

export STANZA_RESOURCES_DIR="${STANZA_RESOURCES_DIR:-/N/project/htrc/stanza_resources_1_15}"
export PYTHONPATH="$SLURM_SUBMIT_DIR/src"
export OMP_NUM_THREADS=1
export MKL_NUM_THREADS=1
export OPENBLAS_NUM_THREADS=1
export NUMEXPR_NUM_THREADS=1
export TOKENIZERS_PARALLELISM=false

cd "$SLURM_SUBMIT_DIR"

PAIRTREE_ROOT="${PAIRTREE_ROOT:-/N/project/htrc/data/ht_text}"
BIBFRAME_ROOT="${BIBFRAME_ROOT:-/N/project/htrc/extracted-features/data/bibframe-jsonld}"
RUN_ROOT="${RUN_ROOT:-outputs/current_run}"
OUTPUT_DIR="${OUTPUT_DIR:-$RUN_ROOT/entities}"
METADATA_DIR="${METADATA_DIR:-$RUN_ROOT/metadata}"
PENDING_DIR="${PENDING_DIR:-$RUN_ROOT/pending}"
STATUS_DIR="${STATUS_DIR:-$RUN_ROOT/status}"
GZIP_LEVEL="${GZIP_LEVEL:-1}"
PAGE_BATCH_SIZE="${PAGE_BATCH_SIZE:-100}"

ID_LIST="${ID_LIST:-htids.txt}"
INPUT_ARGS=()
if [ "${INPUT_MODE:-unsharded}" = "sharded" ]; then
    : "${SHARD_MANIFEST:?SHARD_MANIFEST is required for sharded input}"
    SHARD_NUMBER=$((SLURM_ARRAY_TASK_ID + 1))
    ID_LIST=$(awk -v target="$SHARD_NUMBER" \
        'NF {count++} count == target {print; exit}' "$SHARD_MANIFEST")
    if [ -z "$ID_LIST" ] || [ ! -f "$ID_LIST" ]; then
        echo "Unable to resolve shard $SHARD_NUMBER from $SHARD_MANIFEST" >&2
        exit 1
    fi
    INPUT_ARGS+=(--input-is-task-shard)
fi

if [ "${FRESH_RUN:-0}" = "1" ]; then
    INPUT_ARGS+=(--skip-checkpoints)
fi

OPTIONAL_ARGS=()
if [ -n "${SUMMARY_DIR:-}" ]; then
    OPTIONAL_ARGS+=(--summary-dir "$SUMMARY_DIR")
fi
if [ -n "${FLAT_OUTPUT_DIR:-}" ]; then
    OPTIONAL_ARGS+=(--flat-output-dir "$FLAT_OUTPUT_DIR")
fi

echo "Input: $ID_LIST"
echo "Output root: $OUTPUT_DIR"

python3 -u run_pipeline.py \
    --pairtree "$PAIRTREE_ROOT" \
    --id-list "$ID_LIST" \
    --output-dir "$OUTPUT_DIR" \
    --metadata-dir "$METADATA_DIR" \
    --pending-dir "$PENDING_DIR" \
    --status-dir "$STATUS_DIR" \
    --bibframe-root "$BIBFRAME_ROOT" \
    --stanza-resources-dir "$STANZA_RESOURCES_DIR" \
    --page-batch-size "$PAGE_BATCH_SIZE" \
    --gzip-level "$GZIP_LEVEL" \
    "${INPUT_ARGS[@]}" \
    "${OPTIONAL_ARGS[@]}"

echo "=========================================================="
echo "Job end: $(date)"
echo "=========================================================="
