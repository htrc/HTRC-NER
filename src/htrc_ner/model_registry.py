"""Pinned NER model choices for the nine production languages."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Union


STANZA_RELEASE = "1.15.1"
STANZA_RESOURCES_VERSION = "1.15.0"
STANZA_NER_MODELS_URL = "https://stanfordnlp.github.io/stanza/ner_models.html"
STANZA_RESOURCES_URL = (
    "https://raw.githubusercontent.com/stanfordnlp/"
    "stanza-resources/main/resources_1.15.0.json"
)

SPACY_RELEASE = "3.8.18"
SPACY_PORTUGUESE_PACKAGE = "pt_core_news_sm"
SPACY_PORTUGUESE_PACKAGE_VERSION = "3.8.0"
SPACY_PORTUGUESE_MODELS_URL = "https://spacy.io/models/pt/"

COMMON_FOUR_ENTITY_TYPES = ("PER", "LOC", "ORG", "MISC")
ONTONOTES_ENTITY_TYPES = (
    "PERSON",
    "NORP",
    "FAC",
    "ORG",
    "GPE",
    "LOC",
    "PRODUCT",
    "EVENT",
    "WORK_OF_ART",
    "LAW",
    "LANGUAGE",
    "DATE",
    "TIME",
    "PERCENT",
    "MONEY",
    "QUANTITY",
    "ORDINAL",
    "CARDINAL",
)


@dataclass(frozen=True)
class StanzaNerModel:
    """One pinned Stanza model used by the production pipeline."""

    language_name: str
    stanza_language: str
    marc_codes: tuple[str, ...]
    corpus: str
    package: str
    model_md5: str
    entity_type_count: int
    entity_types: tuple[str, ...]

    @property
    def backend(self) -> str:
        return "stanza"


@dataclass(frozen=True)
class SpacyNerModel:
    """One pinned spaCy model used by the production pipeline."""

    language_name: str
    spacy_language: str
    marc_codes: tuple[str, ...]
    corpus: str
    package: str
    package_version: str
    entity_type_count: int
    entity_types: tuple[str, ...]

    @property
    def backend(self) -> str:
        return "spacy"


STANZA_NER_MODELS = (
    StanzaNerModel(
        "Spanish", "es", ("spa",), "CoNLL02", "conll02",
        "ba3889a3195e27ee196ce8e920e6672f", 4, COMMON_FOUR_ENTITY_TYPES,
    ),
    StanzaNerModel(
        "German", "de", ("deu", "ger"), "GermEval 2014", "germeval2014_charlm",
        "2063eb4b3ce5acbc9ec7a3f601dee016", 4, COMMON_FOUR_ENTITY_TYPES,
    ),
    StanzaNerModel(
        "French", "fr", ("fra", "fre"), "WikiNER Gold", "wikinergold_charlm",
        "56330843300178f593d079cc964a81af", 4, COMMON_FOUR_ENTITY_TYPES,
    ),
    StanzaNerModel(
        "Simplified Chinese", "zh-hans", ("zho", "chi"), "OntoNotes", "ontonotes",
        "939a7ce435c2e6398703180f75cb652c", 18, ONTONOTES_ENTITY_TYPES,
    ),
    StanzaNerModel(
        "Japanese", "ja", ("jpn",), "GSD", "gsd",
        "45e015a4107196aa4dacf29428f69fa8", 22,
        (
            "CARDINAL", "DATE", "EVENT", "FAC", "GPE", "LANGUAGE", "LAW",
            "LOC", "MONEY", "MOVEMENT", "NORP", "ORDINAL", "ORG", "PERCENT",
            "PERSON", "PET_NAME", "PHONE", "PRODUCT", "QUANTITY", "TIME",
            "TITLE_AFFIX", "WORK_OF_ART",
        ),
    ),
    StanzaNerModel(
        "Russian", "ru", ("rus",), "WikiNER", "wikiner",
        "380de9be0a928c0abea3d29017645e5f", 4, COMMON_FOUR_ENTITY_TYPES,
    ),
    StanzaNerModel(
        "Italian", "it", ("ita",), "FBK", "fbk",
        "b1bc8f21ab5ba4ee061cb529b2246c64", 3, ("LOC", "ORG", "PER"),
    ),
    StanzaNerModel(
        "Arabic", "ar", ("ara",), "AQMAR", "aqmar_charlm",
        "6508b3459e4f608d411012a9c2a7176f", 4, COMMON_FOUR_ENTITY_TYPES,
    ),
)

SPACY_NER_MODELS = (
    SpacyNerModel(
        "Portuguese",
        "pt",
        ("por",),
        "Portuguese news",
        SPACY_PORTUGUESE_PACKAGE,
        SPACY_PORTUGUESE_PACKAGE_VERSION,
        4,
        ("LOC", "MISC", "ORG", "PER"),
    ),
)

NerModel = Union[StanzaNerModel, SpacyNerModel]
PRODUCTION_NER_MODELS: tuple[NerModel, ...] = STANZA_NER_MODELS + SPACY_NER_MODELS

STANZA_NER_MODELS_BY_LANGUAGE = {
    model.stanza_language: model for model in STANZA_NER_MODELS
}
SPACY_NER_MODELS_BY_LANGUAGE = {
    model.spacy_language: model for model in SPACY_NER_MODELS
}
MARC_TO_STANZA_NER_LANGUAGE = {
    marc_code: model.stanza_language
    for model in STANZA_NER_MODELS
    for marc_code in model.marc_codes
}
MARC_TO_SPACY_NER_LANGUAGE = {
    marc_code: model.spacy_language
    for model in SPACY_NER_MODELS
    for marc_code in model.marc_codes
}


def stanza_model_for_marc(language: str) -> StanzaNerModel | None:
    """Return the selected Stanza model for a production MARC code."""
    stanza_language = MARC_TO_STANZA_NER_LANGUAGE.get(language.strip().lower())
    if stanza_language is None:
        return None
    return STANZA_NER_MODELS_BY_LANGUAGE[stanza_language]


def spacy_model_for_marc(language: str) -> SpacyNerModel | None:
    """Return the selected spaCy model for a production MARC code."""
    spacy_language = MARC_TO_SPACY_NER_LANGUAGE.get(language.strip().lower())
    if spacy_language is None:
        return None
    return SPACY_NER_MODELS_BY_LANGUAGE[spacy_language]


def ner_model_for_marc(language: str) -> NerModel | None:
    """Return the configured production model for a MARC code."""
    return stanza_model_for_marc(language) or spacy_model_for_marc(language)
