"""Volume-level language resolution for the nine production languages."""

from __future__ import annotations

from collections.abc import Iterable
from functools import lru_cache
from pathlib import Path
from typing import Any
import bz2
import json
import re

from .config import LANGUAGE_SAMPLE_START_INDEX, LANGUAGE_SAMPLE_STOP_INDEX
from .exceptions import LanguageResolutionError, UnsupportedLanguageError
from .io import Page, find_jsonld_path
from .model_registry import (
    PRODUCTION_NER_MODELS,
    SPACY_NER_MODELS,
    STANZA_NER_MODELS,
    ner_model_for_marc,
)


LANGUAGE_ALIASES = {
    marc_code: model.marc_codes[0]
    for model in PRODUCTION_NER_MODELS
    for marc_code in model.marc_codes
}
LANGUAGE_ALIASES.update(
    {
        model.stanza_language: model.marc_codes[0]
        for model in STANZA_NER_MODELS
    }
)
LANGUAGE_ALIASES.update(
    {
        "es": "spa",
        "de": "deu",
        "fr": "fra",
        "zh": "zho",
        "ja": "jpn",
        "ru": "rus",
        "it": "ita",
        "pt": "por",
        "ar": "ara",
        **{
            model.spacy_language: model.marc_codes[0]
            for model in SPACY_NER_MODELS
        },
    }
)

LANGID_TO_MARC = {
    "es": "spa",
    "de": "deu",
    "fr": "fra",
    "zh": "zho",
    "ja": "jpn",
    "ru": "rus",
    "it": "ita",
    "pt": "por",
    "ar": "ara",
}

LANGID_CONFIDENCE_THRESHOLD_PER_CHARACTER = -25.0

LANGUAGE_CODE_PATTERN = re.compile(r"(?:^|/)([a-z]{3})$")


def canonicalize_language(language: str) -> str:
    """Normalize bibliographic aliases to one internal MARC-style code."""
    normalized = (language or "").strip().lower()
    return LANGUAGE_ALIASES.get(normalized, normalized)


def _language_code_from_value(value: Any) -> str | None:
    if isinstance(value, str):
        candidate = value.strip().lower()
        if candidate in LANGUAGE_ALIASES:
            return canonicalize_language(candidate)
        if re.fullmatch(r"[a-z]{3}", candidate):
            return canonicalize_language(candidate)
        match = LANGUAGE_CODE_PATTERN.search(candidate)
        return canonicalize_language(match.group(1)) if match else None

    if isinstance(value, list):
        for item in value:
            code = _language_code_from_value(item)
            if code:
                return code
        return None

    if isinstance(value, dict):
        for preferred_key in ("@value", "id", "@id"):
            if preferred_key in value:
                code = _language_code_from_value(value[preferred_key])
                if code:
                    return code
        for nested_value in value.values():
            code = _language_code_from_value(nested_value)
            if code:
                return code

    return None


def _find_language_value(node: Any) -> str | None:
    if isinstance(node, dict):
        for key, value in node.items():
            local_key = key.rsplit("/", 1)[-1].rsplit("#", 1)[-1].lower()
            if local_key == "language":
                code = _language_code_from_value(value)
                if code:
                    return code
        for value in node.values():
            code = _find_language_value(value)
            if code:
                return code
    elif isinstance(node, list):
        for value in node:
            code = _find_language_value(value)
            if code:
                return code
    return None


def read_jsonld_language(metadata_path: Path) -> str | None:
    """Read the first MARC-style language code from compressed JSON-LD."""
    try:
        with bz2.open(metadata_path, "rt", encoding="utf-8") as metadata_file:
            document = json.load(metadata_file)
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise LanguageResolutionError(
            f"Could not parse language metadata at {metadata_path}: {error}"
        ) from error
    return _find_language_value(document)


class ProductionLanguageResolver:
    """Resolve one volume language and require a production NER model."""

    def resolve_from_metadata(
        self,
        htid: str,
        metadata_root: Path | None,
    ) -> str | None:
        """Resolve metadata without reading volume text when metadata is available."""
        if metadata_root is None:
            return None
        metadata_path = find_jsonld_path(htid, metadata_root)
        if metadata_path is None:
            return None
        language = read_jsonld_language(metadata_path)
        return self._require_supported(language) if language else None

    def resolve_from_pages(
        self,
        htid: str,
        sample_pages: Iterable[Page],
    ) -> str:
        """Resolve a language from a bounded text sample."""
        pages = list(sample_pages)
        selected_pages = (
            pages[LANGUAGE_SAMPLE_START_INDEX:LANGUAGE_SAMPLE_STOP_INDEX]
            if len(pages) > LANGUAGE_SAMPLE_STOP_INDEX
            else pages
        )
        sample_text = " ".join(
            page.text for page in selected_pages if page.text and page.text.strip()
        ).lower()
        if not sample_text.strip() and len(pages) > LANGUAGE_SAMPLE_STOP_INDEX:
            sample_text = " ".join(
                page.text for page in pages if page.text and page.text.strip()
            ).lower()
        if not sample_text:
            raise LanguageResolutionError(
                f"No usable text was available to resolve the language for {htid}."
            )

        langid = _configured_langid()
        iso_language, confidence = langid.classify(sample_text)
        normalized_confidence = confidence / max(len(sample_text), 1)
        if normalized_confidence < LANGID_CONFIDENCE_THRESHOLD_PER_CHARACTER:
            raise LanguageResolutionError(
                "Language detection confidence was too low for "
                f"{htid}: '{iso_language}' at {normalized_confidence:.1f} per character."
            )

        detected_language = LANGID_TO_MARC.get(iso_language, iso_language)
        return self._require_supported(detected_language)

    def resolve(
        self,
        htid: str,
        sample_pages: Iterable[Page],
        metadata_root: Path | None,
    ) -> str:
        metadata_language = self.resolve_from_metadata(htid, metadata_root)
        if metadata_language is not None:
            return metadata_language
        return self.resolve_from_pages(htid, sample_pages)

    @staticmethod
    def _require_supported(language: str) -> str:
        normalized = canonicalize_language(language)
        model = ner_model_for_marc(normalized)
        if model is None:
            raise UnsupportedLanguageError(normalized)
        return model.marc_codes[0]


@lru_cache(maxsize=1)
def _configured_langid():
    """Load and constrain langid once per worker process."""
    try:
        import langid
    except ImportError as error:
        raise LanguageResolutionError(
            "Language metadata is unavailable and the langid fallback is not installed."
        ) from error
    langid.set_languages(list(LANGID_TO_MARC))
    return langid
