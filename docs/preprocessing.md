# NER Preprocessing Policy

This document describes every text transformation performed before named entity recognition. The HTRC N-grams pipeline is a read-only reference for shared cleanup behavior. NER intentionally differs where an N-grams tokenization rule would alter or delete an entity's written form.

## Processing Order

### 1. Scanner Boilerplate Page Check

The full page is compared case-insensitively with the configured high-confidence scanner and digitization phrases. A matching page is skipped before NER processing.

Examples include `Digitized by Google`, `Internet Archive`, and `HathiTrust Digital Library`.

This check is phrase-based. It does not remove a page merely because it contains a broad word such as `library`.

### 2. Blank Outer Lines

Empty lines are removed from the beginning and end of the page. Blank lines inside the page are preserved.

### 3. Header and Footer Lines

Margin inspection runs only when at least eight non-trimmed page lines remain. At most two lines are removed from the beginning and two from the end.

A margin line is removed only when it matches one of these conditions:

1. At least 70 percent of its non-space characters are digits or limited page-number punctuation.
2. It is an isolated Roman numeral.
3. It begins with a configured structural keyword for the resolved volume language, such as German `KAPITEL`, French `CHAPITRE`, or Russian `ГЛАВА`.

Short uppercase text is not sufficient by itself. This preserves names such as `JACOB B. MOORE` and `EMMA GOLDMAN`.

The shared language-specific keyword lists come from the established HTRC N-grams profiles. Languages without a reviewed keyword list use only the script-neutral numeric and Roman-numeral checks; they do not inherit English structural words.

### 4. Physical Line-Break Hyphenation

A word broken across exactly one physical line break is rejoined.

```text
Abra-
ham
```

becomes:

```text
Abraham
```

Only horizontal spaces or tabs may surround that one newline. The rule does not cross blank lines, page numbers, or paragraph boundaries. This prevents false combinations such as `17891793`, `374Johnson's Camp`, and `HispaniJune 3 arum`.

### 5. Zero-Width Characters

Zero-width space, zero-width non-joiner, zero-width joiner, and byte-order-mark characters are removed without inserting a visible space.

### 6. Preserved Text

NER preserves the following before model processing:

- Capitalization
- Numbers
- Punctuation
- Apostrophes
- Inline hyphens
- Unicode superscripts
- Unicode subscripts

For example, `Anheuser-Busch` remains `Anheuser-Busch`; it is not rewritten as `Anheuser - Busch`. The selected NER backend may tokenize punctuation internally, but the pipeline does not alter the input surface form first.

### 7. NER Processing

The cleaned page is passed to the configured tokenizer and NER model. Eight languages use Stanza, while Portuguese uses spaCy. The exported mention contains the entity text and entity type, while character offsets and sentence positions are not exported.

## Language Resolution Before Preprocessing

Language is resolved once per volume before page-level NER begins.

1. Bibframe JSON-LD metadata is checked first.
2. MARC and legacy language aliases are canonicalized.
3. If metadata is unavailable, `langid` is restricted to the configured language set.
4. For long volumes, page indexes 40 through 79 form the primary fallback sample.
5. If that interior window is empty, all pages read for language sampling are used.
6. Low-confidence or unsupported results are sent to pending instead of using an incorrect NER model.

The pipeline reads through page index 80 so the full fallback window is available. Increasing the window provides more evidence, but it cannot guarantee correct detection when OCR is severely corrupted.

## Deliberate Differences from N-grams

The following differences are intentional:

1. NER does not separate inline hyphens into punctuation tokens because that changes entity surface text.
2. NER does not use the generic short-uppercase margin rule because uppercase names can be valid entities.
3. NER preserves superscript and subscript characters because they can occur inside scientific names, formulas, dates, and other entity mentions.

No changes are made to the HTRC N-grams repository by the NER pipeline.
