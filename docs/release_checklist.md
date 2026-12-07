# Production Release Checklist

## 1. Local Verification

Run the focused repository tests before copying or pulling the release on BigRed200:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
bash -n submit.sh submit_campaign.sh submit_wave.sh submit_bigred.slurm \
  finalize_run.slurm dispatch_campaign.slurm preflight_production.slurm
```

These checks cover failure classification, truncated gzip checkpoints, dispatcher retry exhaustion, missing production shards, wave reconciliation, cleaning, Pairtree paths, exports, and mention-level output.

## 2. Nine-Language Canary on BigRed200

Create two-volume canary shards for all nine production languages:

```bash
python3 scripts/create_canary_shards.py \
  --shard-counts /N/project/htrc/HTRC-NER/shards/production_20261207/shard_counts.tsv \
  --output-dir /N/project/htrc/HTRC-NER/shards/canary_20261207 \
  --volumes-per-language 2
```

Submit the nine canary tasks with the production worker resources:

```bash
SHARD_MANIFEST=/N/project/htrc/HTRC-NER/shards/canary_20261207/shards_manifest.txt \
RUN_ROOT=/N/project/htrc/HTRC-NER/outputs/canary_20261207 \
TASK_CPUS=4 TASK_MEMORY=32GB MAX_CONCURRENT_TASKS=9 \
bash submit.sh
```

Set `SLURM_QOS=highprio` only when that QOS is approved for the campaign.

## 3. Manual Quality Record

Review representative entities for every canary language. Update `docs/ner_manual_validation.tsv` with the number of volumes reviewed, status, limitations, reviewer, and review date. The current `not_run` entries intentionally show that this release check remains incomplete.

## 4. Production Submission

`submit_campaign.sh` creates a 4-CPU, 32-GB compute-node preflight. The preflight validates all 43,866 shard files and 4,386,064 globally unique HTIDs, then sequentially loads all nine model routes and runs a 100-page inference. The continuous dispatcher has an `afterok` dependency on this preflight and cannot start when validation fails.

Keep the production defaults unchanged: 100 pages per inference batch, four workers per task, 32 GB initial memory, 480 NER tasks, and a 500-job queue ceiling.
