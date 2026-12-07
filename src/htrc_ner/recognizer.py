"""Named entity recognizers for the production languages."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from importlib import metadata as importlib_metadata
from pathlib import Path
from typing import Protocol
import gc
import os

from .exceptions import SpacyModelError, StanzaModelError, UnsupportedLanguageError
from .model_registry import (
    SPACY_RELEASE,
    STANZA_RELEASE,
    NerModel,
    SpacyNerModel,
    StanzaNerModel,
    ner_model_for_marc,
)


@dataclass(frozen=True)
class EntityMention:
    """One entity mention returned by an NER model."""

    text: str
    entity_type: str


class EntityRecognizer(Protocol):
    """Contract shared by the Stanza and spaCy recognizers."""

    def extract(self, text: str) -> list[EntityMention]:
        """Extract entity mentions from one cleaned page."""

    def extract_many(self, texts: Sequence[str]) -> list[list[EntityMention]]:
        """Extract entity mentions from multiple independent pages."""

    def close(self) -> None:
        """Release the loaded model."""


class StanzaModelRecognizer:
    """Lazy-loading wrapper around one production Stanza model."""

    def __init__(
        self,
        model: StanzaNerModel,
        resources_dir: Path | None = None,
    ):
        self.model = model
        self._resources_dir = resources_dir or _resources_dir_from_environment()
        self._pipeline = None

    def _load_pipeline(self):
        if self._pipeline is not None:
            return self._pipeline

        try:
            import stanza
            from stanza.pipeline.core import DownloadMethod

            if stanza.__version__ != STANZA_RELEASE:
                raise StanzaModelError(
                    "The installed Stanza version is "
                    f"{stanza.__version__}; this repository requires "
                    f"Stanza {STANZA_RELEASE}."
                )

            arguments = {
                "lang": self.model.stanza_language,
                "processors": "tokenize,ner",
                "package": {"ner": self.model.package},
                "download_method": DownloadMethod.REUSE_RESOURCES,
                "verbose": False,
            }
            if self._resources_dir is not None:
                arguments["dir"] = str(self._resources_dir)

            self._pipeline = stanza.Pipeline(**arguments)
        except StanzaModelError:
            raise
        except Exception as error:
            raise StanzaModelError(
                f"Could not initialize the {self.model.language_name} "
                f"{self.model.corpus} model. Confirm that the configured Stanza "
                f"resources include '{self.model.package}'. Detail: {error}"
            ) from error

        return self._pipeline

    def extract(self, text: str) -> list[EntityMention]:
        return self.extract_many([text])[0]

    def extract_many(self, texts: Sequence[str]) -> list[list[EntityMention]]:
        if not texts:
            return []

        pipeline = self._load_pipeline()
        bulk_process = getattr(pipeline, "bulk_process", None)
        if callable(bulk_process):
            documents = bulk_process(list(texts))
        else:
            documents = [pipeline(text) for text in texts]

        if len(documents) != len(texts):
            raise StanzaModelError(
                "Stanza returned a different number of documents than the input batch."
            )
        return [self._mentions_from_document(document) for document in documents]

    def close(self) -> None:
        self._pipeline = None
        gc.collect()

    @staticmethod
    def _mentions_from_document(document) -> list[EntityMention]:
        mentions = []
        for entity in document.ents:
            entity_text = " ".join(entity.text.split())
            if entity_text:
                mentions.append(
                    EntityMention(text=entity_text, entity_type=entity.type)
                )
        return mentions


class SpacyModelRecognizer:
    """Lazy-loading wrapper around the Portuguese spaCy NER model."""

    def __init__(self, model: SpacyNerModel):
        self.model = model
        self._pipeline = None

    def _load_pipeline(self):
        if self._pipeline is not None:
            return self._pipeline

        try:
            import spacy

            if spacy.__version__ != SPACY_RELEASE:
                raise SpacyModelError(
                    "The installed spaCy version is "
                    f"{spacy.__version__}; this repository requires "
                    f"spaCy {SPACY_RELEASE}."
                )
            installed_model_version = importlib_metadata.version(self.model.package)
            if installed_model_version != self.model.package_version:
                raise SpacyModelError(
                    f"The installed {self.model.package} version is "
                    f"{installed_model_version}; this repository requires "
                    f"{self.model.package_version}."
                )

            self._pipeline = spacy.load(
                self.model.package,
                enable=["tok2vec", "ner"],
            )
            if "ner" not in self._pipeline.pipe_names:
                raise SpacyModelError(
                    f"The {self.model.package} pipeline does not contain NER."
                )
        except SpacyModelError:
            raise
        except Exception as error:
            raise SpacyModelError(
                f"Could not initialize the {self.model.language_name} "
                f"{self.model.package} model. Detail: {error}"
            ) from error

        return self._pipeline

    def extract(self, text: str) -> list[EntityMention]:
        return self.extract_many([text])[0]

    def extract_many(self, texts: Sequence[str]) -> list[list[EntityMention]]:
        if not texts:
            return []

        pipeline = self._load_pipeline()
        documents = list(pipeline.pipe(texts, batch_size=len(texts)))
        if len(documents) != len(texts):
            raise SpacyModelError(
                "spaCy returned a different number of documents than the input batch."
            )
        return [self._mentions_from_document(document) for document in documents]

    def close(self) -> None:
        self._pipeline = None
        gc.collect()

    @staticmethod
    def _mentions_from_document(document) -> list[EntityMention]:
        mentions = []
        for entity in document.ents:
            entity_text = " ".join(entity.text.split())
            if entity_text:
                mentions.append(
                    EntityMention(text=entity_text, entity_type=entity.label_)
                )
        return mentions


class ProductionRecognizerPool:
    """Keep only the active production model in each worker process."""

    def __init__(self, resources_dir: Path | None = None):
        self._resources_dir = resources_dir or _resources_dir_from_environment()
        self._active_key: tuple[str, str] | None = None
        self._active_recognizer: EntityRecognizer | None = None

    def model_for_language(self, language: str) -> NerModel:
        model = ner_model_for_marc(language)
        if model is None:
            raise UnsupportedLanguageError(language)
        return model

    def recognizer_for_language(self, language: str) -> EntityRecognizer:
        model = self.model_for_language(language)
        key = (model.backend, model.package)
        if self._active_key == key and self._active_recognizer is not None:
            return self._active_recognizer

        if self._active_recognizer is not None:
            self._active_recognizer.close()

        if isinstance(model, StanzaNerModel):
            recognizer: EntityRecognizer = StanzaModelRecognizer(
                model,
                self._resources_dir,
            )
        elif isinstance(model, SpacyNerModel):
            recognizer = SpacyModelRecognizer(model)
        else:
            raise UnsupportedLanguageError(language)

        self._active_key = key
        self._active_recognizer = recognizer
        return recognizer


def _resources_dir_from_environment() -> Path | None:
    configured = os.environ.get("STANZA_RESOURCES_DIR")
    return Path(configured).expanduser() if configured else None
