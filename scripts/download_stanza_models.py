#!/usr/bin/env python3
"""Download selected Stanza tokenizer and NER packages from the pinned release."""

from __future__ import annotations

from pathlib import Path
import argparse
import json

import stanza

from htrc_ner.model_registry import (
    STANZA_NER_MODELS,
    STANZA_RELEASE,
    stanza_model_for_marc,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--resources-dir",
        type=Path,
        default=Path.home() / "stanza_resources_1_15",
    )
    parser.add_argument(
        "--marc-code",
        action="append",
        default=[],
        help="MARC language code to download. Repeat for multiple languages.",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Download all registered models. This requires substantial storage.",
    )
    return parser.parse_args()


def selected_models(args: argparse.Namespace):
    if args.all and args.marc_code:
        raise SystemExit("Use either --all or --marc-code, not both.")
    if args.all:
        return list(STANZA_NER_MODELS)
    if not args.marc_code:
        raise SystemExit("Provide at least one --marc-code or use --all.")

    models = []
    seen_languages = set()
    for raw_code in args.marc_code:
        code = raw_code.strip().lower()
        model = stanza_model_for_marc(code)
        if model is None:
            raise SystemExit(f"No registered Stanza NER model supports '{code}'.")
        if model.stanza_language not in seen_languages:
            models.append(model)
            seen_languages.add(model.stanza_language)
    return models


def download_model(model, resources_dir: Path) -> None:
    stanza.download(
        model.stanza_language,
        processors={"ner": model.package},
        package=None,
        model_dir=str(resources_dir),
    )

    resources_path = resources_dir / "resources.json"
    with resources_path.open("r", encoding="utf-8") as input_file:
        resources = json.load(input_file)
    tokenizer_package = resources[model.stanza_language]["default_processors"][
        "tokenize"
    ]

    stanza.download(
        model.stanza_language,
        processors={
            "tokenize": tokenizer_package,
            "ner": model.package,
        },
        package=None,
        model_dir=str(resources_dir),
        download_json=False,
    )


def main() -> None:
    args = parse_args()
    if stanza.__version__ != STANZA_RELEASE:
        raise SystemExit(
            "This repository is pinned to Stanza "
            f"{STANZA_RELEASE}, but {stanza.__version__} is installed."
        )

    models = selected_models(args)
    for model in models:
        print(
            f"Downloading {model.language_name}: "
            f"{model.stanza_language}/{model.package}"
        )
        download_model(model, args.resources_dir)


if __name__ == "__main__":
    main()
