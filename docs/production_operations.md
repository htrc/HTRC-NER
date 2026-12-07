# Production Operations

## Inputs

Production starts from an approved metadata CSV containing `htid` and `lang` columns. The shard builder accepts only the nine registered production languages, canonicalizes MARC aliases, and creates language-homogeneous TSV shards with approximately 100 volumes each.

Each shard has this schema:

```text
htid	language	zip_size_bytes
```

The ZIP-size field is reserved for future scheduling metadata and may be empty. The builder also writes `shards_manifest.txt`, `shard_counts.tsv`, and `sharding_metadata.json`.

## Campaign Submission

`submit_campaign.sh` divides the shard manifest into 80-task waves and starts a continuous dispatcher. The dispatcher fills a bounded queue budget, observes finalized wave reports, and submits another wave whenever enough capacity becomes available. This avoids waiting for every task in one large wave before replenishing idle slots.

Important settings:

| Setting | Default | Purpose |
| --- | ---: | --- |
| `WAVE_SIZE` | 80 | Shard tasks submitted together |
| `QUEUE_BUDGET` | 500 | Maximum user jobs counted by the dispatcher |
| `MAX_QUEUE_BUDGET` | 500 | Hard ceiling for runtime queue-budget changes |
| `MAX_CONCURRENT_TASKS` | 480 | Hard ceiling for active or queued NER task elements |
| `TASK_CPUS` | 4 | Worker processes per shard task |
| `TASK_MEMORY` | 32GB | Memory for the first wave attempt |
| `RETRY_TASK_MEMORY` | 48GB | Memory used only when the prior array reports `OUT_OF_MEMORY` |
| `MAX_WAVE_ATTEMPTS` | 2 | Maximum submissions for one wave |
| `SLURM_QOS` | empty | Optional approved QOS passed to preflight, workers, finalizers, and dispatchers |

The 500-job queue budget permits up to six 80-task waves, approximately 480 NER tasks, while retaining room for finalizers and dispatcher jobs. As one mini-wave finishes, another can be submitted. The dispatcher also counts the user's unrelated SLURM jobs, so it reduces campaign submissions when other work is present.

The campaign first submits one 4-CPU, 32-GB compute-node preflight. It confirms that all 43,866 shard files exist, validates their schemas, counts, languages, and 4,386,064 globally unique HTIDs, then sequentially loads all nine NER routes and runs 100-page inference batches without downloading models. The dispatcher has an `afterok` dependency on this preflight. With 80-task mini-waves, the production campaign contains 549 waves.

Set `SLURM_QOS=highprio` only when that QOS is approved. When unset, no QOS is requested explicitly.

The dispatcher rereads two control files every 30 seconds. To reduce NER concurrency to 300 without stopping the campaign:

```bash
printf '300\n' > /path/to/RUN_ROOT/control/CAMPAIGN_NAME/max_concurrent_tasks
```

Restore the normal limit with `480`. The separate `queue_budget` file controls all queued jobs and cannot exceed 500.

## Recovery

Each volume is written to a temporary compressed file and atomically renamed only after validation. A rerun checks the canonical `.tsv.gz` path first. Complete files are checkpointed; missing or invalid files are processed again.

Each array task writes one pending TSV and one status JSON. The wave finalizer requires all expected task files, consolidates them into attempt-specific staging paths, and reconciles pending rows against status totals and expected wave records. Only a reconciled pair is atomically published to the canonical `waves/` directories, with pending published first and status second. The dispatcher therefore cannot accept an invalid attempt as complete. It retries a wave whose finalizer ended without complete reports. Completed volume files are reused as checkpoints, so only volumes without valid outputs run NER again. The retry remains at 32 GB unless SLURM reports an `OUT_OF_MEMORY` task in the prior array; only then does it use 48 GB. Missing or corrupt source volumes, volumes without readable text, unsupported languages, language-resolution failures, and clearly invalid records are terminal pending results. Model, dependency, permission, Lustre read, output, and unexpected failures fail the task so recovery can retry them.

Task pending and optional result logs are rewritten when the same task starts again. This prevents stale pending rows from an interrupted attempt from being counted after a successful SLURM requeue. Canonical volume outputs are not rewritten when their checkpoints are complete.

If a dispatcher job fails instead of reaching its normal handoff, restart only the dispatcher with the existing configuration file. Do not rerun `submit_campaign.sh`:

```bash
export DISPATCH_CONFIG=/path/to/RUN_ROOT/control/CAMPAIGN_NAME/dispatch_config.json
sbatch --export=ALL,DISPATCH_CONFIG="$DISPATCH_CONFIG" dispatch_campaign.slurm
```

The submission ledger and canonical volume checkpoints allow dispatch to continue without reprocessing completed volumes. Start only one replacement dispatcher; its campaign lock rejects overlapping dispatchers.

## Output Layout

```text
RUN_ROOT/
  entities/                       canonical Pairtree-mirrored TSV.GZ files
  metadata/
    provenance/                   software and model provenance
  pending/
    slurm_JOB_ID/                 temporary task pending files
    campaigns/CAMPAIGN/
      waves/                      finalized wave pending reports
      pending_volumes.tsv         final campaign pending report
  status/
    slurm_JOB_ID/                 temporary task status files
    campaigns/CAMPAIGN/
      waves/                      finalized wave status reports
      campaign_summary.json       terminal campaign totals
  logs/                           consolidated and finalizer logs
  control/CAMPAIGN/               wave manifests and submission ledger
```

Research users need the files under `entities/`. The remaining directories support reproducibility, monitoring, diagnosis, and safe recovery.

## Completion Rule

A campaign is complete only when every selected input record is represented by either a successful or checkpointed volume result, or by one final pending record with a reason code. `campaign_summary.json` validates those terminal totals against the record count in the campaign manifest.
