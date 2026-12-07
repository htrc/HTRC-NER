# Manual Production Language Validation

## Goal

Each production language must be reviewed on real HathiTrust OCR before it is approved. A model appearing in the registry confirms technical availability, not research quality on historical books.

## Per-Language Procedure

1. Select at least three volumes when available: one with relatively few entities, one near the median, and one with many entities.
2. Run the normal pipeline so language resolution, cleaning, model processing, export, and provenance are exercised together.
3. Generate deterministic review samples from the completed result logs.
4. Inspect entity text, labels, OCR artifacts, token boundaries, and repeated structural text.
5. Record one decision: `usable`, `usable_with_limitations`, or `not_usable`.
6. Document concrete examples of important OCR or model limitations.
7. Continue to production only for languages marked `usable` or `usable_with_limitations` after team review.

## Review Sample Command

```bash
python3 scripts/prepare_manual_review.py \
    --results-dir runs/current/summary \
    --review-dir runs/current/manual_review \
    --volumes-per-language 3 \
    --mentions-per-volume 200
```

The command creates one sampled TSV per selected volume and a `review_manifest.csv` file. Reviewers fill in the decision, limitations, reviewer, and date columns. The sampled TSV retains the production schema and does not alter the canonical volume output.

Result CSV generation is optional during full production. Enable `SUMMARY_DIR` for the smaller validation run that supplies this review workflow.

## What to Inspect

- Are person, organization, place, date, and other native model labels generally recognizable?
- Does OCR noise dominate the extracted entities?
- Are words regularly split or joined incorrectly?
- Are running headers, scanner text, page numbers, or formulas being identified as entities repeatedly?
- Are important historical names consistently missed or assigned clearly incorrect labels?
- Does the output remain useful despite the documented errors?

Do not reject a language because of a few isolated mistakes. Mark it `not_usable` only when errors are systematic enough that researchers cannot reasonably use the entities.

## Pending Behavior

Unsupported-language errors and Stanza or spaCy initialization failures inherit from the pipeline's expected error hierarchy. The command-line runner records those volumes in the run-specific pending log and continues with the next volume. A failed model must not produce a partial canonical TSV.

## Validation Record

The committed tracker is `docs/ner_manual_validation.tsv`. Keep every language at `not_run` until representative outputs from the pinned production model have been inspected. Outputs produced by another backend or model release do not validate the pinned model.
