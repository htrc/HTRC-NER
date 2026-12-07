#!/usr/bin/env python3
"""Verify every pinned production NER model without downloading anything."""

from __future__ import annotations

from importlib import metadata as importlib_metadata
from pathlib import Path
import argparse
import hashlib
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from htrc_ner.model_registry import (
    SPACY_NER_MODELS,
    SPACY_RELEASE,
    STANZA_NER_MODELS,
    STANZA_RELEASE,
)
from htrc_ner.recognizer import SpacyModelRecognizer, StanzaModelRecognizer


SMOKE_TEXT_BY_LANGUAGE = {
    "es": "María visitó Madrid y trabajó con la Universidad de Salamanca.",
    "de": "Anna besuchte Berlin und arbeitete an der Universität Heidelberg.",
    "fr": "Marie visita Paris et travailla avec l'Université de Lyon.",
    "zh-hans": "李明访问了北京大学，并在上海工作。",
    "ja": "田中は東京大学を訪れ、大阪で働いた。",
    "ru": "Анна посетила Москву и работала в Санкт-Петербурге.",
    "it": "Maria visitò Roma e lavorò con l'Università di Bologna.",
    "ar": "زارت مريم القاهرة وعملت في جامعة بغداد.",
    "pt": "Maria visitou Lisboa e trabalhou na Universidade de Coimbra.",
}


def file_md5(path: Path) -> str:
    digest = hashlib.md5(usedforsecurity=False)
    with path.open("rb") as input_file:
        for chunk in iter(lambda: input_file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def require_model_file(
    resources_dir: Path,
    resources: dict,
    language: str,
    processor: str,
    package: str,
) -> None:
    entry = resources.get(language, {}).get(processor, {}).get(package)
    if not isinstance(entry, dict):
        raise RuntimeError(
            f"resources.json does not register {language}/{processor}/{package}"
        )
    path = resources_dir / language / processor / f"{package}.pt"
    if not path.is_file():
        raise RuntimeError(f"Required Stanza model file is missing: {path}")
    expected_md5 = entry.get("md5")
    if expected_md5 and file_md5(path) != expected_md5:
        raise RuntimeError(f"Stanza model checksum does not match: {path}")
    for dependency in entry.get("dependencies", ()):
        require_model_file(
            resources_dir,
            resources,
            language,
            dependency["model"],
            dependency["package"],
        )


def verify_stanza(resources_dir: Path, page_batch_size: int) -> None:
    installed_version = importlib_metadata.version("stanza")
    if installed_version != STANZA_RELEASE:
        raise RuntimeError(
            f"Stanza {STANZA_RELEASE} is required; found {installed_version}"
        )
    resources_path = resources_dir / "resources.json"
    with resources_path.open("r", encoding="utf-8") as input_file:
        resources = json.load(input_file)

    for model in STANZA_NER_MODELS:
        language_entry = resources.get(model.stanza_language, {})
        tokenizer_package = language_entry.get("default_processors", {}).get(
            "tokenize"
        )
        if not tokenizer_package:
            raise RuntimeError(
                f"No default tokenizer is registered for {model.stanza_language}"
            )
        require_model_file(
            resources_dir,
            resources,
            model.stanza_language,
            "tokenize",
            tokenizer_package,
        )
        require_model_file(
            resources_dir,
            resources,
            model.stanza_language,
            "ner",
            model.package,
        )
        resources_md5 = language_entry["ner"][model.package].get("md5")
        if resources_md5 != model.model_md5:
            raise RuntimeError(
                f"Pinned checksum differs from resources.json for "
                f"{model.stanza_language}/{model.package}"
            )
        recognizer = StanzaModelRecognizer(model, resources_dir)
        try:
            batches = recognizer.extract_many(
                [SMOKE_TEXT_BY_LANGUAGE[model.stanza_language]] * page_batch_size
            )
            if len(batches) != page_batch_size:
                raise RuntimeError(
                    f"Stanza {model.language_name} returned {len(batches)} pages; "
                    f"expected {page_batch_size}"
                )
            mention_count = sum(len(mentions) for mentions in batches)
        finally:
            recognizer.close()
        print(
            f"Verified Stanza {model.language_name}: "
            f"{model.stanza_language}/{model.package}; "
            f"{page_batch_size} pages, {mention_count} mentions"
        )


def verify_spacy(page_batch_size: int) -> None:
    import spacy

    if spacy.__version__ != SPACY_RELEASE:
        raise RuntimeError(
            f"spaCy {SPACY_RELEASE} is required; found {spacy.__version__}"
        )
    for model in SPACY_NER_MODELS:
        installed_version = importlib_metadata.version(model.package)
        if installed_version != model.package_version:
            raise RuntimeError(
                f"{model.package} {model.package_version} is required; "
                f"found {installed_version}"
            )
        recognizer = SpacyModelRecognizer(model)
        try:
            batches = recognizer.extract_many(
                [SMOKE_TEXT_BY_LANGUAGE[model.spacy_language]] * page_batch_size
            )
            if len(batches) != page_batch_size:
                raise RuntimeError(
                    f"spaCy {model.language_name} returned {len(batches)} pages; "
                    f"expected {page_batch_size}"
                )
            mention_count = sum(len(mentions) for mentions in batches)
        finally:
            recognizer.close()
        print(
            f"Verified spaCy {model.language_name}: "
            f"{model.package} {installed_version}; "
            f"{page_batch_size} pages, {mention_count} mentions"
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--resources-dir", required=True, type=Path)
    parser.add_argument("--page-batch-size", type=int, default=100)
    args = parser.parse_args()
    if not args.resources_dir.is_dir():
        raise SystemExit(f"Stanza resources directory is missing: {args.resources_dir}")
    if args.page_batch_size <= 0:
        raise SystemExit("--page-batch-size must be positive")
    import torch

    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    verify_stanza(args.resources_dir, args.page_batch_size)
    verify_spacy(args.page_batch_size)
    print("All nine production NER routes are installed and verified.")


if __name__ == "__main__":
    main()
