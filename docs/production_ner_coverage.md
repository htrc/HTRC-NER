# Production NER Model Coverage

## Scope

The production pipeline supports exactly nine volume languages. Eight use Stanza 1.15.1. Portuguese uses spaCy 3.8.18 because Stanza 1.15 does not provide a pretrained Portuguese NER model.

The machine-readable routing policy is maintained in `src/htrc_ner/model_registry.py`. Languages not listed below are intentionally sent to the pending log.

## Registered Models

| Language | MARC code or aliases | Backend | Backend code | Selected corpus | Package | Entity types |
| --- | --- | --- | --- | --- | --- | ---: |
| Spanish | `spa` | Stanza | `es` | CoNLL02 | `conll02` | 4 |
| German | `deu`, `ger` | Stanza | `de` | GermEval 2014 | `germeval2014_charlm` | 4 |
| French | `fra`, `fre` | Stanza | `fr` | WikiNER Gold | `wikinergold_charlm` | 4 |
| Simplified Chinese | `zho`, `chi` | Stanza | `zh-hans` | OntoNotes | `ontonotes` | 18 |
| Japanese | `jpn` | Stanza | `ja` | GSD | `gsd` | 22 |
| Russian | `rus` | Stanza | `ru` | WikiNER | `wikiner` | 4 |
| Italian | `ita` | Stanza | `it` | FBK | `fbk` | 3 |
| Portuguese | `por` | spaCy | `pt` | Portuguese news | `pt_core_news_sm` 3.8.0 | 4 |
| Arabic | `ara` | Stanza | `ar` | AQMAR | `aqmar_charlm` | 4 |

## Runtime Policy

1. Resolve one language per volume.
2. Reject languages outside the nine-language allowlist.
3. Select the pinned Stanza model for eight languages or the pinned spaCy model for Portuguese.
4. Reuse the active model for consecutive volumes of the same language.
5. Release the active model before switching languages or backends.
6. Preserve each model's native entity labels in the common three-column output.

Model availability does not establish quality on historical OCR. Every language still requires representative manual review before production release.
