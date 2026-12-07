"""Reproducibility metadata for each local or SLURM run."""

from datetime import datetime, timezone
from importlib import metadata as importlib_metadata
from pathlib import Path
from typing import Any
import hashlib
import json
import subprocess
import sys

from .config import (
    OUTPUT_SCHEMA_VERSION,
    PIPELINE_VERSION,
)
from .model_registry import (
    SPACY_NER_MODELS,
    SPACY_RELEASE,
    STANZA_NER_MODELS,
    STANZA_RELEASE,
    STANZA_RESOURCES_VERSION,
)


def package_version(name: str) -> str:
    try:
        return importlib_metadata.version(name)
    except importlib_metadata.PackageNotFoundError:
        return "unavailable"


def git_commit(repository_root: Path) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(repository_root), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return result.stdout.strip() if result.returncode == 0 else "unknown"


def stanza_model_registry_metadata(resources_dir: Path) -> list[dict[str, Any]]:
    """Record selected packages and whether each model is installed locally."""
    resources_path = resources_dir / "resources.json"
    try:
        with resources_path.open("r", encoding="utf-8") as input_file:
            resources = json.load(input_file)
    except (OSError, json.JSONDecodeError):
        resources = {}

    registry = []
    for model in STANZA_NER_MODELS:
        language_resources = resources.get(model.stanza_language, {})
        resources_md5 = (
            language_resources
            .get("ner", {})
            .get(model.package, {})
            .get("md5", "unavailable")
        )
        tokenizer_package = language_resources.get("default_processors", {}).get(
            "tokenize",
            "unavailable",
        )
        tokenizer_md5 = (
            language_resources
            .get("tokenize", {})
            .get(tokenizer_package, {})
            .get("md5", "unavailable")
        )
        model_path = (
            resources_dir
            / model.stanza_language
            / "ner"
            / f"{model.package}.pt"
        )
        registry.append(
            {
                "backend": "stanza",
                "language": model.stanza_language,
                "marc_codes": list(model.marc_codes),
                "corpus": model.corpus,
                "package": model.package,
                "entity_type_count": model.entity_type_count,
                "expected_md5": model.model_md5,
                "resources_md5": resources_md5,
                "tokenizer_package": tokenizer_package,
                "tokenizer_md5": tokenizer_md5,
                "installed": model_path.is_file(),
            }
        )
    return registry


def spacy_model_registry_metadata() -> list[dict[str, Any]]:
    """Record the pinned Portuguese spaCy model and installation status."""
    registry = []
    for model in SPACY_NER_MODELS:
        installed_version = package_version(model.package)
        registry.append(
            {
                "backend": "spacy",
                "language": model.spacy_language,
                "marc_codes": list(model.marc_codes),
                "corpus": model.corpus,
                "package": model.package,
                "expected_package_version": model.package_version,
                "installed_package_version": installed_version,
                "entity_type_count": model.entity_type_count,
                "installed": installed_version == model.package_version,
            }
        )
    return registry


def build_run_provenance(
    run_id: str,
    repository_root: Path,
    resources_dir: Path,
    page_batch_size: int,
) -> dict[str, Any]:
    """Build the immutable settings and dependency record for one run."""
    return {
        "run_id": run_id,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "pipeline_version": PIPELINE_VERSION,
        "output_schema_version": OUTPUT_SCHEMA_VERSION,
        "git_commit": git_commit(repository_root),
        "python_version": sys.version.split()[0],
        "stanza_version": package_version("stanza"),
        "expected_stanza_release": STANZA_RELEASE,
        "stanza_resources_version": STANZA_RESOURCES_VERSION,
        "stanza_resources_manifest_sha256": _file_sha256(
            resources_dir / "resources.json"
        ),
        "spacy_version": package_version("spacy"),
        "expected_spacy_release": SPACY_RELEASE,
        "langid_version": package_version("langid"),
        "ner_backends": ["stanza", "spacy"],
        "stanza_model_registry": stanza_model_registry_metadata(resources_dir),
        "spacy_model_registry": spacy_model_registry_metadata(),
        "entity_type_policy": "model_native",
        "output_unit": "mention_level",
        "aggregation": "none",
        "entity_order": "deterministic_page_shuffle",
        "position_fields_exported": False,
        "page_batch_size": page_batch_size,
    }


def _file_sha256(path: Path) -> str:
    if not path.is_file():
        return "unavailable"
    digest = hashlib.sha256()
    try:
        with path.open("rb") as input_file:
            for chunk in iter(lambda: input_file.read(1024 * 1024), b""):
                digest.update(chunk)
    except OSError:
        return "unavailable"
    return digest.hexdigest()
