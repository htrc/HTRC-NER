# Pipeline Architecture

## High-Level Design

```mermaid
flowchart LR
    A[Metadata CSV] --> B[Language-specific shards]
    B --> C[Campaign waves]
    C --> D[SLURM array task]
    D --> E[Pairtree ZIP locator]
    D --> F[Shard language]
    E --> G[Single-pass page stream]
    F --> H[Nine-language model registry]
    G --> I[Conservative page cleaning]
    I --> J[100-page model batches]
    H --> K[Active Stanza or spaCy tokenizer and NER model]
    J --> K
    K --> L[Deterministic mention records]
    L --> M[Atomic TSV.GZ output]
    D --> N[Pending and task status records]
    N --> O[Wave and campaign reports]
```

The research output remains one mention-level TSV per volume with exactly three columns:

```text
page_seq	entity	type
```

## Low-Level Design

| Component | Responsibility |
| --- | --- |
| `scripts/create_language_shards.py` | Stream the approved metadata CSV into deterministic language-homogeneous task shards. |
| `scripts/validate_production_inputs.py` | Validate every shard, record count, language, and globally unique HTID on a compute node. |
| `scripts/verify_production_models.py` | Load-test all nine pinned model routes with 100-page inference batches. |
| `submit_campaign.sh` and `submit_wave.sh` | Build bounded submission waves and submit each array with its finalizer. |
| `scripts/dispatch_campaign.py` | Maintain the queue budget, refill freed capacity, retry failed waves, and finalize the campaign. |
| `cli.py` | Process one task shard, reuse complete checkpoints, and write task-level pending and status records. |
| `io.py` | Resolve Pairtree paths, preserve source page sequences, stream ZIP pages, and locate Bibframe metadata. |
| `language.py` | Prefer volume-level Bibframe metadata and use a bounded, confidence-checked `langid` fallback only when needed. |
| `cleaning.py` | Remove high-confidence scanner pages and margin lines, merge physical line-break hyphenation, and preserve entity-bearing surface text. |
| `model_registry.py` | Pin the eight Stanza models, Portuguese spaCy model, and production MARC aliases. |
| `recognizer.py` | Load one active Stanza or spaCy model, process independent pages in bulk, and return flat entity mentions. |
| `records.py` | Retain duplicate mentions while removing original within-page mention order. |
| `export.py` | Stream rows to a temporary compressed TSV, validate it, fsync it, and publish it with an atomic rename. |
| `provenance.py` | Record software versions, tokenizer and NER packages, model checksums, the resource-manifest checksum, and run settings. |
| `finalize_run.slurm` | Consolidate one array's pending records, status files, and scheduler logs for the dispatcher. |
| `scripts/validate_wave_reports.py` | Reconcile finalized wave totals before the dispatcher accepts completion. |
| `scripts/publish_wave_reports.py` | Atomically publish a reconciled pending/status pair, with status published last as the completion signal. |

## Performance Design

1. Production tasks receive an authoritative language from the shard, so they do not perform metadata lookup or language sampling.
2. For local one-column HTID lists, metadata is checked before volume text is opened. If bounded language sampling is required, sampled pages are reused during extraction and the ZIP is not reopened.
3. Cleaned pages are sent to the active NER backend in batches of up to 100 pages.
4. Entity rows are written incrementally. Memory use depends on the page batch, not the number of entities in the volume.
5. Every production task shard contains one language. A worker loads only that language's selected NER model.
6. Same-language volumes reuse the active model across the task shard.
7. SLURM CPU counts are passed to common numerical libraries to avoid unbounded thread creation.
8. Canonical output, run manifests, pending reports, and status summaries use atomic publication or immutable creation patterns.
9. The continuous dispatcher submits up to six 80-task waves, approximately 480 NER tasks, within a 500-job queue budget. It refills capacity as waves finish, and retries reuse complete volume checkpoints.

## Backend Policy

The production allowlist contains exactly nine languages. Spanish, German, French, Simplified Chinese, Japanese, Russian, Italian, and Arabic use Stanza 1.15.1. Portuguese uses spaCy 3.8.18 with `pt_core_news_sm` 3.8.0. Every other language is written to the pending log rather than processed with an unintended model.

## Work Requiring BigRed200

The following work cannot be completed from the local source checkout alone:

1. Confirm the eight pinned Stanza model packages and Portuguese spaCy package on the compute node.
2. Run representative HathiTrust volumes for each production language.
3. Confirm throughput and memory with the fixed 100-page, 4-CPU, 32-GB worker architecture.
4. Complete the manual language-quality tracker before approving production.
