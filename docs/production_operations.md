# Production Operations

## Inputs

Production starts from an approved metadata CSV containing `htid` and `lang` columns. The shard builder accepts only the nine registered production languages, canonicalizes MARC aliases, and creates language-homogeneous TSV shards with approximately 100 volumes each.

Each shard has this schema:

```text
htid	language	zip_size_bytes
```

The ZIP-size field is reserved for future scheduling metadata and may be empty. The builder also writes `shards_manifest.txt`, `shard_counts.tsv`, and `sharding_metadata.json`.

## Campaign Submission

`submit_campaign.sh` divides the shard manifest into bounded waves. One or more lanes may be used. When a wave finishes, `finalize_run.slurm` validates its terminal task records and submits the next wave in the same lane.

Important settings:

| Setting | Default | Purpose |
| --- | ---: | --- |
| `WAVE_SIZE` | 500 | Maximum shard tasks in one wave |
| `CAMPAIGN_LANES` | 1 | Independent wave chains |
| `MAX_CONCURRENT_TASKS` | 300 | Concurrent array tasks per lane |
| `TASK_CPUS` | 4 | Worker processes per shard task |
| `TASK_MEMORY` | 32GB | Memory for the first wave attempt |
| `RETRY_TASK_MEMORY` | 48GB | Memory for a retry attempt |
| `MAX_WAVE_ATTEMPTS` | 2 | Maximum submissions for one wave |

The combined lane concurrency must remain within the scheduler's submitted-job limit.

## Recovery

Each volume is written to a temporary compressed file and atomically renamed only after validation. A rerun checks the canonical `.tsv.gz` path first. Complete files are checkpointed; missing or invalid files are processed again.

Each array task writes one pending TSV and one status JSON. The wave finalizer requires all expected task files before producing wave-level reports. If finalization fails and another attempt is allowed, the wave is resubmitted with checkpoint reuse and the configured retry memory.

Task pending and optional result logs are rewritten when the same task starts again. This prevents stale pending rows from an interrupted attempt from being counted after a successful SLURM requeue. Canonical volume outputs are not rewritten when their checkpoints are complete.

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
