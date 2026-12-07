"""Command-line and SLURM entrypoint for production NER extraction."""

from __future__ import annotations

from collections import Counter
from contextlib import ExitStack
from dataclasses import asdict, dataclass
from multiprocessing import Pool
from pathlib import Path
from typing import Any
import argparse
import csv
import os
import time

from .config import (
    DEFAULT_GZIP_LEVEL,
    DEFAULT_PAGE_BATCH_SIZE,
    OUTPUT_SCHEMA_VERSION,
    PIPELINE_VERSION,
)
from .exceptions import (
    CorruptZipError,
    LanguageResolutionError,
    NoReadablePagesError,
    NoTextPagesError,
    OutputValidationError,
    RecognizerOutputError,
    SpacyModelError,
    StanzaModelError,
    UnsupportedLanguageError,
    VolumeReadError,
    ZipNotFoundError,
    ZipPermissionError,
    ZipReadError,
)
from .export import atomic_write_json, mirror_entity_tsv, write_json_once
from .io import htid_to_flat_output_path, htid_to_output_path, htid_to_zip_path
from .language import canonicalize_language
from .model_registry import (
    PRODUCTION_NER_MODELS,
    SPACY_NER_MODELS,
    SPACY_RELEASE,
    STANZA_NER_MODELS,
    STANZA_RELEASE,
    STANZA_RESOURCES_VERSION,
    ner_model_for_marc,
)
from .pipeline import MultilingualNerPipeline
from .provenance import build_run_provenance
from .recognizer import ProductionRecognizerPool


@dataclass(frozen=True)
class InputRecord:
    """One volume selected from a plain list or production task shard."""

    htid: str
    language: str | None
    zip_size_bytes: int | None


RESULT_FIELDS = (
    "htid",
    "zip_path",
    "language",
    "output_file",
    "flat_output_file",
    "total_pages",
    "source_text_pages",
    "failed_pages",
    "decoding_warnings",
    "processed_pages",
    "boilerplate_pages",
    "entity_mentions",
    "entity_rows",
    "ner_backend",
    "ner_corpus",
    "ner_model",
    "duration_seconds",
    "status",
    "run_id",
)
PENDING_FIELDS = ("htid", "reason_code", "detail")

_WORKER_PIPELINE: MultilingualNerPipeline | None = None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Extract mention-level named entities from HathiTrust volumes."
    )
    parser.add_argument("--pairtree", required=True, type=Path)
    parser.add_argument("--id-list", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--metadata-dir", required=True, type=Path)
    parser.add_argument("--pending-dir", required=True, type=Path)
    parser.add_argument("--status-dir", required=True, type=Path)
    parser.add_argument("--summary-dir", type=Path)
    parser.add_argument(
        "--flat-output-dir",
        type=Path,
        default=None,
        help="Optional local-review mirror. Do not enable for production.",
    )
    parser.add_argument(
        "--bibframe-root",
        type=Path,
        default=Path("/N/project/htrc/extracted-features/data/bibframe-jsonld"),
    )
    parser.add_argument(
        "--stanza-resources-dir",
        type=Path,
        default=Path(
            os.environ.get(
                "STANZA_RESOURCES_DIR",
                Path.home() / "stanza_resources_1_15",
            )
        ),
    )
    parser.add_argument(
        "--max-zip-size-mb",
        type=float,
        default=0.0,
        help="Optional archive-size limit. Zero disables the limit.",
    )
    parser.add_argument(
        "--page-batch-size",
        type=int,
        default=DEFAULT_PAGE_BATCH_SIZE,
    )
    parser.add_argument(
        "--gzip-level",
        type=int,
        default=DEFAULT_GZIP_LEVEL,
    )
    parser.add_argument(
        "--input-is-task-shard",
        action="store_true",
        help="Treat the complete input file as this array task's language shard.",
    )
    parser.add_argument(
        "--skip-checkpoints",
        action="store_true",
        help="Reprocess volumes even when a complete output already exists.",
    )
    return parser


def run_id_from_environment() -> str:
    array_job_id = os.environ.get("SLURM_ARRAY_JOB_ID")
    job_id = os.environ.get("SLURM_JOB_ID")
    if array_job_id:
        return f"slurm_{array_job_id}"
    if job_id:
        return f"slurm_{job_id}"
    return f"local_{time.strftime('%Y%m%d_%H%M%S')}"


def load_input_records(path: Path) -> list[InputRecord]:
    """Load a one-column HTID list or an HTID/language task shard."""
    records: list[InputRecord] = []
    seen: dict[str, str | None] = {}
    with path.open("r", encoding="utf-8", newline="") as input_file:
        for line_number, line in enumerate(input_file, start=1):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            fields = stripped.split("\t")
            htid = fields[0].strip()
            language = fields[1].strip().lower() if len(fields) > 1 else ""
            if htid.lower() == "htid":
                continue
            if not htid:
                continue
            zip_size_bytes = None
            if len(fields) > 2 and fields[2].strip():
                try:
                    zip_size_bytes = int(fields[2].strip())
                except ValueError as error:
                    raise RuntimeError(
                        f"Invalid ZIP size on line {line_number} of {path}: "
                        f"{fields[2]!r}"
                    ) from error
            canonical_language = (
                canonicalize_language(language) if language else None
            )
            previous_language = seen.get(htid)
            if htid in seen:
                if (
                    previous_language
                    and canonical_language
                    and previous_language != canonical_language
                ):
                    raise RuntimeError(
                        f"Conflicting languages for {htid} in {path}: "
                        f"{previous_language!r} and {canonical_language!r}"
                    )
                continue
            seen[htid] = canonical_language
            records.append(InputRecord(htid, canonical_language, zip_size_bytes))
    return records


def validate_task_shard(records: list[InputRecord]) -> str:
    """Require one supported language on every production shard row."""
    missing = [record.htid for record in records if not record.language]
    if missing:
        raise RuntimeError(
            "Production task shards require a language for every HTID; "
            f"first missing record: {missing[0]}"
        )
    languages = {record.language for record in records}
    if len(languages) != 1:
        raise RuntimeError(
            "Production task shards must be language-homogeneous; found: "
            + ", ".join(sorted(language for language in languages if language))
        )
    language = next(iter(languages))
    if language is None or ner_model_for_marc(language) is None:
        raise RuntimeError(f"No production NER model supports shard language {language!r}")
    return language


def sanitize_log_field(value: Any, max_length: int | None = None) -> str:
    sanitized = str(value).replace("\t", " ").replace("\r", " ").replace("\n", " ")
    if max_length is not None and len(sanitized) > max_length:
        return sanitized[:max_length] + "..."
    return sanitized


def _initialize_worker(
    resources_dir: str,
    max_zip_size_mb: float,
    page_batch_size: int,
    gzip_level: int,
) -> None:
    global _WORKER_PIPELINE
    _WORKER_PIPELINE = MultilingualNerPipeline(
        recognizer_pool=ProductionRecognizerPool(Path(resources_dir)),
        max_zip_size_mb=max_zip_size_mb,
        page_batch_size=page_batch_size,
        gzip_level=gzip_level,
    )


def _pending_reason(error: Exception) -> tuple[str, str]:
    if isinstance(error, ZipNotFoundError):
        return "ZIP_NOT_FOUND", error.detail
    if isinstance(error, CorruptZipError):
        return "ZIP_CORRUPT", error.detail
    if isinstance(error, ZipPermissionError):
        return "ZIP_PERMISSION_DENIED", error.detail
    if isinstance(error, ZipReadError):
        return "ZIP_READ_ERROR", error.detail
    if isinstance(error, NoTextPagesError):
        return "NO_TEXT_PAGES", str(error)
    if isinstance(error, NoReadablePagesError):
        return "NO_READABLE_PAGES", str(error)
    if isinstance(error, UnsupportedLanguageError):
        return "UNSUPPORTED_LANGUAGE", str(error)
    if isinstance(error, LanguageResolutionError):
        return "LANGUAGE_RESOLUTION_FAILED", str(error)
    if isinstance(error, StanzaModelError):
        return "STANZA_MODEL_UNAVAILABLE", str(error)
    if isinstance(error, SpacyModelError):
        return "SPACY_MODEL_UNAVAILABLE", str(error)
    if isinstance(error, RecognizerOutputError):
        return "RECOGNIZER_OUTPUT_ERROR", str(error)
    if isinstance(error, OutputValidationError):
        return "OUTPUT_VALIDATION_ERROR", str(error)
    if isinstance(error, ImportError):
        return "MISSING_DEPENDENCY", str(error)
    if isinstance(error, VolumeReadError):
        return "VOLUME_READ_ERROR", str(error)
    if isinstance(error, ValueError):
        return "INVALID_VOLUME", str(error)
    return "UNEXPECTED_ERROR", f"{type(error).__name__}: {error}"


def _process_one(arguments: tuple[Any, ...]) -> dict[str, Any]:
    global _WORKER_PIPELINE
    if _WORKER_PIPELINE is None:
        raise RuntimeError("Worker pipeline was not initialized")
    (
        record,
        pairtree_root,
        output_root,
        flat_output_root,
        metadata_root,
        check_existing,
    ) = arguments
    try:
        zip_path = htid_to_zip_path(record.htid, Path(pairtree_root))
        if not zip_path.is_file():
            raise ZipNotFoundError(zip_path, "calculated Pairtree path does not exist")
        output_path = htid_to_output_path(record.htid, Path(output_root))
        result = _WORKER_PIPELINE.process_volume(
            htid=record.htid,
            zip_path=zip_path,
            output_path=output_path,
            metadata_root=Path(metadata_root) if metadata_root else None,
            language_hint=record.language,
            check_existing=check_existing,
        )
        flat_output_file = ""
        if flat_output_root:
            flat_output_path = htid_to_flat_output_path(
                record.htid,
                Path(flat_output_root),
            )
            mirror_entity_tsv(output_path, flat_output_path)
            flat_output_file = str(flat_output_path)
        data = asdict(result)
        data.update({"zip_path": str(zip_path), "flat_output_file": flat_output_file})
        return {"type": "success", "data": data}
    except Exception as error:
        reason_code, detail = _pending_reason(error)
        return {
            "type": "pending",
            "htid": record.htid,
            "reason_code": reason_code,
            "detail": detail,
        }


def _manifest(args: argparse.Namespace) -> dict[str, Any]:
    return {
        "pipeline_version": PIPELINE_VERSION,
        "output_schema_version": OUTPUT_SCHEMA_VERSION,
        "language_policy": "production_shard_else_volume_metadata",
        "ner_backends": ["stanza", "spacy"],
        "gliner_enabled": False,
        "stanza_release": STANZA_RELEASE,
        "stanza_resources_version": STANZA_RESOURCES_VERSION,
        "spacy_release": SPACY_RELEASE,
        "registered_stanza_languages": sorted(
            model.stanza_language for model in STANZA_NER_MODELS
        ),
        "registered_spacy_languages": sorted(
            model.spacy_language for model in SPACY_NER_MODELS
        ),
        "production_marc_codes": sorted(
            {code for model in PRODUCTION_NER_MODELS for code in model.marc_codes}
        ),
        "output_columns": ["page_seq", "entity", "type"],
        "output_format": "tsv.gz",
        "output_unit": "mention_level",
        "aggregation": "none",
        "ordered_mentions_exported": False,
        "entity_order": "deterministic_page_shuffle",
        "character_offsets_exported": False,
        "flat_output_enabled": args.flat_output_dir is not None,
        "page_batch_size": args.page_batch_size,
        "gzip_level": args.gzip_level,
    }


def main() -> None:
    args = build_parser().parse_args()
    if not args.pairtree.is_dir():
        raise SystemExit(f"Pairtree root does not exist: {args.pairtree}")
    if not args.id_list.is_file():
        raise SystemExit(f"Input list does not exist: {args.id_list}")
    if args.page_batch_size <= 0:
        raise SystemExit("--page-batch-size must be positive")
    if not 0 <= args.gzip_level <= 9:
        raise SystemExit("--gzip-level must be between 0 and 9")
    if args.max_zip_size_mb < 0:
        raise SystemExit("--max-zip-size-mb cannot be negative")

    input_records = load_input_records(args.id_list)
    if not input_records:
        raise SystemExit(f"Input list is empty: {args.id_list}")
    if args.input_is_task_shard:
        validate_task_shard(input_records)

    task_id = int(os.environ.get("SLURM_ARRAY_TASK_ID", "0"))
    total_tasks = int(os.environ.get("SLURM_ARRAY_TASK_COUNT", "1"))
    requested_workers = int(os.environ.get("SLURM_CPUS_PER_TASK", "1"))
    task_records = (
        input_records
        if args.input_is_task_shard
        else input_records[task_id::total_tasks]
    )
    if not task_records:
        raise SystemExit(f"Task {task_id} has no assigned input records")

    run_id = run_id_from_environment()
    provenance_run_id = os.environ.get("PROVENANCE_RUN_ID", run_id)
    write_provenance = os.environ.get("WRITE_PROVENANCE", "1") == "1"
    repository_root = Path(__file__).resolve().parents[2]

    write_json_once(args.output_dir / "run_metadata.json", _manifest(args))
    if task_id == 0 and write_provenance:
        provenance = build_run_provenance(
            run_id=provenance_run_id,
            repository_root=repository_root,
            resources_dir=args.stanza_resources_dir,
            page_batch_size=args.page_batch_size,
        )
        provenance.update(
            {
                "output_format": "tsv.gz",
                "gzip_level": args.gzip_level,
                "gliner_enabled": False,
            }
        )
        write_json_once(
            args.metadata_dir / "provenance" / f"{provenance_run_id}.json",
            provenance,
            ignored_fields=frozenset({"created_at_utc"}),
        )

    results_dir = args.summary_dir / run_id if args.summary_dir else None
    pending_dir = args.pending_dir / run_id
    status_dir = args.status_dir / run_id
    pending_dir.mkdir(parents=True, exist_ok=True)
    status_dir.mkdir(parents=True, exist_ok=True)
    if results_dir:
        results_dir.mkdir(parents=True, exist_ok=True)

    pending_path = pending_dir / f"task_{task_id:04d}.tsv"
    result_path = results_dir / f"task_{task_id:04d}.csv" if results_dir else None
    existing_pending: set[tuple[str, str]] = set()

    counts = Counter()
    started = time.monotonic()
    task_arguments = [
        (
            record,
            str(args.pairtree),
            str(args.output_dir),
            str(args.flat_output_dir) if args.flat_output_dir else None,
            str(args.bibframe_root) if args.bibframe_root else None,
            not args.skip_checkpoints,
        )
        for record in task_records
    ]

    worker_count = min(requested_workers, len(task_records))
    print(
        f"Task {task_id}/{total_tasks}: {len(task_records)} volume(s), "
        f"{worker_count} worker(s)",
        flush=True,
    )
    with ExitStack() as stack:
        pending_file = stack.enter_context(
            pending_path.open("w", encoding="utf-8", newline="")
        )
        pending_writer = csv.DictWriter(
            pending_file,
            fieldnames=PENDING_FIELDS,
            delimiter="\t",
            lineterminator="\n",
        )
        pending_writer.writeheader()
        pending_file.flush()

        result_file = None
        result_writer = None
        if result_path:
            result_file = stack.enter_context(
                result_path.open("w", encoding="utf-8", newline="")
            )
            result_writer = csv.DictWriter(
                result_file,
                fieldnames=RESULT_FIELDS,
                lineterminator="\n",
            )
            result_writer.writeheader()

        with Pool(
            processes=worker_count,
            initializer=_initialize_worker,
            initargs=(
                str(args.stanza_resources_dir),
                args.max_zip_size_mb,
                args.page_batch_size,
                args.gzip_level,
            ),
        ) as pool:
            for outcome in pool.imap_unordered(_process_one, task_arguments):
                counts["attempted"] += 1
                if outcome["type"] == "success":
                    data = outcome["data"]
                    data["run_id"] = run_id
                    counts["successful"] += 1
                    if data["status"] == "checkpointed_existing":
                        counts["checkpointed"] += 1
                    else:
                        counts["processed_new"] += 1
                    if result_writer is not None and result_file is not None:
                        result_writer.writerow(
                            {field: data.get(field, "") for field in RESULT_FIELDS}
                        )
                        result_file.flush()
                else:
                    counts["pending"] += 1
                    key = (outcome["htid"], outcome["reason_code"])
                    if key not in existing_pending:
                        pending_writer.writerow(
                            {
                                "htid": sanitize_log_field(outcome["htid"]),
                                "reason_code": sanitize_log_field(outcome["reason_code"]),
                                "detail": sanitize_log_field(
                                    outcome.get("detail", ""),
                                    max_length=2000,
                                ),
                            }
                        )
                        pending_file.flush()
                        os.fsync(pending_file.fileno())
                        existing_pending.add(key)

    status = {
        "schema_version": "1.0",
        "run_id": run_id,
        "task_id": task_id,
        "input_records": len(task_records),
        "attempted": counts["attempted"],
        "successful": counts["successful"],
        "processed_new": counts["processed_new"],
        "checkpointed": counts["checkpointed"],
        "pending": counts["pending"],
        "elapsed_seconds": round(time.monotonic() - started, 3),
    }
    if status["attempted"] != status["successful"] + status["pending"]:
        raise RuntimeError("Task terminal counts are inconsistent")
    if status["attempted"] != status["input_records"]:
        raise RuntimeError("Task did not attempt every assigned volume")
    atomic_write_json(status_dir / f"task_{task_id:04d}.json", status)
    print(
        f"Task {task_id} complete: {status['successful']} successful, "
        f"{status['pending']} pending, {status['checkpointed']} checkpointed",
        flush=True,
    )


if __name__ == "__main__":
    main()
