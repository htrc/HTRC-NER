# Entity Output Contract

Every supported language uses the same mention-level compressed TSV schema. Files use the `.tsv.gz` extension:

```text
page_seq\tentity\ttype
```

| Column | Meaning |
| --- | --- |
| `page_seq` | Page sequence preserved from the source page filename |
| `entity` | Entity surface text returned by the selected NER model |
| `type` | Native entity label returned by that model |

The HTID remains in the output filename and is not repeated in every row. Duplicate mentions are retained as separate rows. The pipeline does not aggregate counts, export character offsets, export sentence or entity sequence numbers, perform entity linking, or perform coreference resolution.

The selected backend's standard flat entities are exported. The pipeline does not attempt to create nested or overlapping entities. Mention rows are deterministically reordered within each page, so the output does not preserve original textual mention order.

Operational result logs may include the volume language, backend, corpus, and model package. These fields describe processing and are not added to the research TSV.

Canonical files use a Pairtree-mirrored directory structure under the configured output root. The filename contains the filesystem-safe encoded HTID. Production output is published only after the compressed stream closes, reaches disk, and passes schema validation.
