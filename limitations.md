# Known Limitations

## Multilingual Routing

The pipeline routes volumes only when their volume-level language maps to one of the nine production languages and its pinned model is installed. Unsupported, unresolved, or missing-model volumes are recorded in the pending-volume log rather than being processed with the wrong model. Every language still requires quality review on historical OCR before production release.

## Model Domain

The selected Stanza models and Portuguese spaCy model were not trained specifically on historical HathiTrust OCR. Accuracy can decline for damaged scans, historical names, unusual capitalization, and older typography. The pipeline exports each model's native labels so the team can evaluate quality before changing the extraction policy.

## Entity Schema

The registry preserves each corpus's native labels rather than pretending that labels with different names or annotation rules are directly equivalent. Cross-language harmonization would simplify analysis but could discard distinctions present in broader corpora.

## Production Language Boundary

Only `spa`, `ger`, `fre`, `chi`, `jpn`, `rus`, `ita`, `por`, and `ara` are in production scope. Portuguese uses spaCy because Stanza 1.15 does not provide a Portuguese pretrained NER model. Other languages are intentionally unsupported. Generic Chinese metadata is routed to the available Simplified Chinese model, which may be unsuitable for Traditional Chinese text.

## Flat Entities

The pipeline exports the standard flat entities returned by Stanza or spaCy. It does not attempt to produce nested or overlapping entities.

## No Entity Linking or Coreference

The pipeline identifies entity text and type only. It does not connect names to knowledge bases, combine aliases, resolve ambiguous names, or connect pronouns to earlier mentions.

## Text Cleanup

The pipeline follows the HTRC N-grams approach for high-confidence scanner boilerplate, language-specific keyword-based margins, numeric margins, zero-width characters, and line-final hyphenation. NER intentionally preserves inline hyphens and Unicode superscript and subscript characters because they can be part of an entity mention. The generic short-uppercase margin rule is not used because it removed valid names such as `JACOB B. MOORE`, `EMMA GOLDMAN`, and `BETTY BAKER` during local review.

Line-final hyphen merging is restricted to exactly one physical line break. This avoids joining unrelated text across blank lines, page numbers, or separate paragraphs. Repeated running headers can still remain when they are not located within the first or last two eligible text lines. Preserving uncertain text is preferred to deleting valid entity mentions.

## Language Fallback

Bibframe JSON-LD metadata is the authoritative language source. When metadata is unavailable, long volumes are sampled from page indexes 40 through 79 and classified only against the nine configured production languages. Larger samples reduce reliance on a small OCR passage, but severely corrupted text can still be misclassified.

## Reconstructivity

The exported dataset contains one row per entity mention and retains the source page sequence. Mention rows are deterministically reordered within each page, and the dataset does not include sentence sequence, character offsets, or surrounding text. Mention-level output contains more information than page-level aggregation, so the final release must undergo reconstructivity review.
