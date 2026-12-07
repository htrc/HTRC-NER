# HTRC Named Entity Pipeline

HTRC Named Entity Pipeline extracts mention-level named entities from HathiTrust volume text. It resolves one language per volume and routes exactly nine production languages to a pinned NER model. Eight languages use Stanza 1.15.1, and Portuguese uses spaCy 3.8.18 with `pt_core_news_sm` 3.8.0.

The project is intentionally separate from HTRC N-grams. It reuses proven storage, metadata, streaming, SLURM, checkpointing, and provenance patterns without carrying over stopword or bigram filters.

## Current Scope

- Volume-level language selection
- Production routing for nine registered NER languages
- Native entity labels from each selected corpus
- Flat, non-overlapping entity spans produced by the selected backend
- One output row per entity mention
- Source page sequences preserved from Pairtree filenames
- Deterministic within-page ordering that does not preserve textual mention order
- No entity linking or coreference
- Stanza for `spa`, `ger`, `fre`, `chi`, `jpn`, `rus`, `ita`, and `ara`
- spaCy for Portuguese (`por`)

## Processing Flow

1. Read language-homogeneous task shards containing approximately 100 HTIDs. The shard language is authoritative for production runs.
2. Resolve each Pairtree ZIP path.
3. For local one-column HTID lists only, resolve the volume language from Bibframe JSON-LD and use constrained, confidence-checked `langid` detection when metadata is unavailable. Long volumes use the interior page window from index 40 through 79.
4. Stream the ZIP archive once. When language fallback needs sample pages, reuse those already-read pages during extraction rather than reopening the archive.
5. Remove high-confidence scanner boilerplate pages.
6. Remove only high-confidence first and last margin lines: structural keywords, mostly numeric lines, and isolated Roman numerals.
7. Merge words broken across exactly one physical line break without crossing blank lines.
8. Remove zero-width characters while preserving Unicode superscripts and subscripts.
9. Preserve capitalization, punctuation, numbers, inline hyphens, superscripts, and subscripts.
10. Select the registered Stanza or spaCy tokenizer and NER model for the resolved language. Reuse the active model for consecutive volumes in that language and release it before switching languages or backends.
11. Process independent pages in bounded model batches and stream entity rows to an atomic temporary TSV.
12. Deterministically reorder mentions within each page so textual mention order is not exported.
13. Compress the volume TSV with deterministic gzip settings and publish it atomically.

The exact preprocessing policy, examples, and known tradeoffs are documented in `docs/preprocessing.md`.

The component design and runtime optimizations are documented in `docs/architecture.md`.

## Output Schema

Each volume produces one compressed TSV (`.tsv.gz`) with the following columns:

| Column | Description |
| --- | --- |
| `page_seq` | Source page sequence preserved from the Pairtree filename |
| `entity` | Entity surface text returned by the selected model |
| `type` | Native entity label returned by the selected model |

Example:

```text
page_seq	entity	type
00000012	Washington	GPE
00000012	Abraham Lincoln	PERSON
00000012	Abraham Lincoln	PERSON
```

Repeated mentions remain repeated rows. Within each page, rows are placed in a deterministic hash-based order rather than their original textual order. Sentence order and character offsets are not exported.

## Installation

Create and activate a Python 3.10 or newer environment, then install the project:

```bash
python3.11 -m venv .venv
source .venv/bin/activate
python3 -m pip install --upgrade pip
python3 -m pip install -e .
```

The installation includes Stanza 1.15.1, spaCy 3.8.18, and the Portuguese `pt_core_news_sm` 3.8.0 model. Download the eight required Stanza models into a clean resource directory:

```bash
python3 scripts/download_stanza_models.py \
    --resources-dir "$HOME/stanza_resources_1_15" \
    --all
```

## Local Execution

```bash
python3 run_pipeline.py \
    --pairtree /path/to/ht_text \
    --id-list htids.txt \
    --output-dir runs/local/entities \
    --flat-output-dir runs/local/entities_flat \
    --metadata-dir runs/local/metadata \
    --pending-dir runs/local/pending \
    --status-dir runs/local/status \
    --bibframe-root /path/to/bibframe-jsonld \
    --stanza-resources-dir "$HOME/stanza_resources_1_15" \
    --page-batch-size 100
```

## BigRed200 Execution

Create the BigRed environment once:

```bash
module load python
python3 -m venv /N/project/htrc/venvs/htrc-ner-stanza
source /N/project/htrc/venvs/htrc-ner-stanza/bin/activate
python3 -m pip install --upgrade pip
python3 -m pip install -e .
python3 scripts/download_stanza_models.py \
    --resources-dir /N/project/htrc/stanza_resources_1_15 \
    --all
```

Create the language-homogeneous production shards on BigRed200 from the approved metadata CSV:

```bash
python3 scripts/create_language_shards.py \
    --metadata-csv /path/to/ic_nonEng_htf_4386064.csv \
    --output-dir /N/project/htrc/HTRC-NER/shards/production \
    --target-volumes 100 \
    --expected-records 4386064
```

Submit the complete shard set with continuous dispatch. The dispatcher uses 80-task waves to keep approximately 480 NER tasks active or queued within a 500-job budget, replenishes freed capacity, and reuses complete volume checkpoints after interruption:

```bash
SHARD_MANIFEST=/N/project/htrc/HTRC-NER/shards/production/shards_manifest.txt \
RUN_ROOT=/N/project/htrc/HTRC-NER/outputs/production \
CAMPAIGN_NAME=production_ner \
bash submit_campaign.sh
```

For a small shard subset or an operational smoke run, use the simpler one-array wrapper:

```bash
SHARD_MANIFEST=/path/to/shards_manifest.txt \
RUN_ROOT=/N/project/htrc/HTRC-NER/outputs/smoke \
bash submit.sh
```

See `docs/production_operations.md` for the campaign layout, controls, and recovery process.
See `docs/release_checklist.md` for the nine-language canary and release gate.

## Tests

Unit tests do not require a downloaded Stanza model:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## Operational Files

The canonical output directory stores compressed research TSV files in a scalable Pairtree-mirrored layout. When `--flat-output-dir` is supplied for review, the pipeline also publishes the same validated files in one flat directory using filesystem-safe HTID filenames. On a shared filesystem, the mirror normally uses hard links. Production campaigns omit the flat mirror. Metadata, pending-volume reports, status summaries, scheduler logs, and campaign control files remain outside the research TSV tree.

The production page batch size is 100. Each backend receives at most 100 independent cleaned pages per inference call, while entity rows continue to stream to disk. Production dispatch uses 80-task mini-waves, a 480-task live worker limit, and a hard 500-job queue budget. Both queue and worker limits can be reduced through campaign control files without stopping the run.

Production shards are language-homogeneous. Each worker therefore loads one selected NER model and reuses it across its assigned volumes.

## Limitations

See `docs/output_schema.md` for the cross-language output contract. See `docs/manual_validation.md` and `docs/ner_manual_validation.tsv` for the language approval workflow and current review status. See `limitations.md` for current limitations. See `docs/production_ner_coverage.md` for the pinned nine-language production inventory.
