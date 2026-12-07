#!/bin/bash

#SBATCH --job-name=htrc_ner_preflight
#SBATCH -A r00124
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=4
#SBATCH --mem=32GB
#SBATCH --time=1-00:00:00
#SBATCH --partition=general
#SBATCH --mail-type=END,FAIL

set -euo pipefail

module load python
VENV_PATH="${VENV_PATH:-/N/project/htrc/venvs/htrc-ner-stanza}"
source "$VENV_PATH/bin/activate"

export OMP_NUM_THREADS=1
export MKL_NUM_THREADS=1
export OPENBLAS_NUM_THREADS=1
export NUMEXPR_NUM_THREADS=1
export TOKENIZERS_PARALLELISM=false
export STANZA_RESOURCES_DIR="${STANZA_RESOURCES_DIR:-/N/project/htrc/stanza_resources_1_15}"

cd "$SLURM_SUBMIT_DIR"

: "${SHARD_MANIFEST:?SHARD_MANIFEST is required}"
: "${SHARD_COUNTS:?SHARD_COUNTS is required}"
: "${EXPECTED_TOTAL_SHARDS:?EXPECTED_TOTAL_SHARDS is required}"
: "${EXPECTED_TOTAL_RECORDS:?EXPECTED_TOTAL_RECORDS is required}"

PAGE_BATCH_SIZE="${PAGE_BATCH_SIZE:-100}"

python3 scripts/validate_production_inputs.py \
    --shard-manifest "$SHARD_MANIFEST" \
    --shard-counts "$SHARD_COUNTS" \
    --expected-shards "$EXPECTED_TOTAL_SHARDS" \
    --expected-records "$EXPECTED_TOTAL_RECORDS" \
    --temporary-root "${TMPDIR:-/tmp}"

python3 scripts/verify_production_models.py \
    --resources-dir "$STANZA_RESOURCES_DIR" \
    --page-batch-size "$PAGE_BATCH_SIZE"

echo "Production preflight completed successfully."
