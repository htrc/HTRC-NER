"""Page-streaming orchestration for one HathiTrust volume."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import chain, islice
from pathlib import Path
from typing import Protocol
import time

from .cleaning import clean_page_text, is_scanner_boilerplate_page
from .config import (
    DEFAULT_PAGE_BATCH_SIZE,
    HEADER_KEYWORDS_BY_LANGUAGE,
    LANGUAGE_SAMPLE_READ_LIMIT,
)
from .exceptions import InvalidVolumeError, RecognizerOutputError
from .export import AtomicEntityTsvWriter, is_complete_entity_tsv
from .io import Page, VolumeReadStats, get_zip_size_mb, stream_volume_pages
from .language import ProductionLanguageResolver, canonicalize_language
from .model_registry import NerModel
from .recognizer import EntityRecognizer
from .records import build_page_records


@dataclass(frozen=True)
class VolumeResult:
    """Operational summary for one processed volume."""

    htid: str
    language: str
    output_file: str
    total_pages: int
    source_text_pages: int
    failed_pages: int
    decoding_warnings: int
    processed_pages: int
    boilerplate_pages: int
    entity_mentions: int
    entity_rows: int
    ner_backend: str
    ner_corpus: str
    ner_model: str
    duration_seconds: float
    status: str


class RecognizerPool(Protocol):
    """Select and reuse the recognizer configured for a volume language."""

    def model_for_language(self, language: str) -> NerModel:
        """Return model metadata for a resolved MARC language."""

    def recognizer_for_language(self, language: str) -> EntityRecognizer:
        """Return a reusable recognizer for a resolved MARC language."""


class MultilingualNerPipeline:
    """Extract mentions with the configured production backend for each volume."""

    def __init__(
        self,
        recognizer_pool: RecognizerPool,
        language_resolver: ProductionLanguageResolver | None = None,
        max_zip_size_mb: float = 150.0,
        page_batch_size: int = DEFAULT_PAGE_BATCH_SIZE,
        gzip_level: int = 1,
    ):
        if page_batch_size <= 0:
            raise ValueError("page_batch_size must be positive.")
        self._recognizer_pool = recognizer_pool
        self._language_resolver = language_resolver or ProductionLanguageResolver()
        self._max_zip_size_mb = max_zip_size_mb
        self._page_batch_size = page_batch_size
        self._gzip_level = gzip_level

    def process_volume(
        self,
        htid: str,
        zip_path: Path,
        output_path: Path,
        metadata_root: Path | None,
        language_hint: str | None = None,
        check_existing: bool = True,
    ) -> VolumeResult:
        started = time.monotonic()

        if check_existing and is_complete_entity_tsv(output_path):
            checkpoint_language = (
                canonicalize_language(language_hint) if language_hint else ""
            )
            checkpoint_model = (
                self._recognizer_pool.model_for_language(checkpoint_language)
                if checkpoint_language
                else None
            )
            return VolumeResult(
                htid=htid,
                language=checkpoint_language,
                output_file=str(output_path),
                total_pages=0,
                source_text_pages=0,
                failed_pages=0,
                decoding_warnings=0,
                processed_pages=0,
                boilerplate_pages=0,
                entity_mentions=0,
                entity_rows=0,
                ner_backend=checkpoint_model.backend if checkpoint_model else "",
                ner_corpus=checkpoint_model.corpus if checkpoint_model else "",
                ner_model=checkpoint_model.package if checkpoint_model else "",
                duration_seconds=0.0,
                status="checkpointed_existing",
            )

        zip_size_mb = get_zip_size_mb(zip_path)
        if self._max_zip_size_mb > 0 and zip_size_mb > self._max_zip_size_mb:
            raise InvalidVolumeError(
                f"Archive is {zip_size_mb:.1f} MB; configured maximum is "
                f"{self._max_zip_size_mb:.1f} MB."
            )

        read_stats = VolumeReadStats()
        if language_hint:
            language = canonicalize_language(language_hint)
            pages = stream_volume_pages(zip_path, read_stats)
        else:
            language, pages = self._resolve_language_and_pages(
                htid,
                zip_path,
                metadata_root,
                read_stats,
            )
        model = self._recognizer_pool.model_for_language(language)
        recognizer = self._recognizer_pool.recognizer_for_language(language)

        total_pages = 0
        processed_pages = 0
        boilerplate_pages = 0
        entity_mentions = 0
        page_batch: list[tuple[str, str]] = []

        with AtomicEntityTsvWriter(
            output_path,
            gzip_level=self._gzip_level,
        ) as writer:
            for page in pages:
                total_pages += 1
                if is_scanner_boilerplate_page(page.text):
                    boilerplate_pages += 1
                    continue

                cleaned_text = clean_page_text(
                    page.text,
                    check_scanner_boilerplate=False,
                    header_keywords=HEADER_KEYWORDS_BY_LANGUAGE.get(language, ()),
                )
                if cleaned_text is None:
                    continue

                page_batch.append((page.sequence, cleaned_text))
                if len(page_batch) >= self._page_batch_size:
                    entity_mentions += self._write_page_batch(
                        writer,
                        recognizer,
                        htid,
                        page_batch,
                    )
                    processed_pages += len(page_batch)
                    page_batch.clear()

            if page_batch:
                entity_mentions += self._write_page_batch(
                    writer,
                    recognizer,
                    htid,
                    page_batch,
                )
                processed_pages += len(page_batch)

        return VolumeResult(
            htid=htid,
            language=language,
            output_file=str(output_path),
            total_pages=total_pages,
            source_text_pages=read_stats.total_page_files,
            failed_pages=read_stats.failed_pages,
            decoding_warnings=read_stats.decoding_warnings,
            processed_pages=processed_pages,
            boilerplate_pages=boilerplate_pages,
            entity_mentions=entity_mentions,
            entity_rows=entity_mentions,
            ner_backend=model.backend,
            ner_corpus=model.corpus,
            ner_model=model.package,
            duration_seconds=round(time.monotonic() - started, 3),
            status="completed",
        )

    def _resolve_language_and_pages(
        self,
        htid: str,
        zip_path: Path,
        metadata_root: Path | None,
        read_stats: VolumeReadStats,
    ) -> tuple[str, Iterable[Page]]:
        resolve_from_metadata = getattr(
            self._language_resolver,
            "resolve_from_metadata",
            None,
        )
        if callable(resolve_from_metadata):
            language = resolve_from_metadata(htid, metadata_root)
            if language is not None:
                return language, stream_volume_pages(zip_path, read_stats)

        pages = iter(stream_volume_pages(zip_path, read_stats))
        sample_pages = list(islice(pages, LANGUAGE_SAMPLE_READ_LIMIT))
        resolve_from_pages = getattr(
            self._language_resolver,
            "resolve_from_pages",
            None,
        )
        if callable(resolve_from_pages):
            language = resolve_from_pages(htid, sample_pages)
        else:
            language = self._language_resolver.resolve(
                htid,
                sample_pages,
                metadata_root,
            )
        return language, chain(sample_pages, pages)

    @staticmethod
    def _write_page_batch(
        writer: AtomicEntityTsvWriter,
        recognizer: EntityRecognizer,
        htid: str,
        page_batch: Sequence[tuple[str, str]],
    ) -> int:
        texts = [text for _, text in page_batch]
        extract_many = getattr(recognizer, "extract_many", None)
        if callable(extract_many):
            mention_batches = extract_many(texts)
        else:
            mention_batches = [recognizer.extract(text) for text in texts]

        if len(mention_batches) != len(page_batch):
            raise RecognizerOutputError(
                "The recognizer returned a different number of pages than requested."
            )

        rows_written = 0
        for (page_sequence, _), mentions in zip(page_batch, mention_batches):
            page_records = build_page_records(htid, page_sequence, mentions)
            writer.write_records(page_records)
            rows_written += len(page_records)
        return rows_written
