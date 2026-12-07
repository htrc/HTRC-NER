"""Stable configuration values for the HTRC NER production pipeline."""

from dataclasses import dataclass

PIPELINE_VERSION = "1.0.0"
OUTPUT_SCHEMA_VERSION = "3.0"
DEFAULT_PAGE_BATCH_SIZE = 100
DEFAULT_GZIP_LEVEL = 1

LANGUAGE_SAMPLE_START_INDEX = 40
LANGUAGE_SAMPLE_STOP_INDEX = 80
LANGUAGE_SAMPLE_READ_LIMIT = LANGUAGE_SAMPLE_STOP_INDEX + 1

ENTITY_OUTPUT_HEADERS = (
    "page_seq",
    "entity",
    "type",
)

HEADER_KEYWORDS_BY_LANGUAGE = {
    "fra": ("CHAPITRE", "LIVRE", "VOLUME", "PAGE", "TOME", "PARTIE"),
    "spa": ("CAPITULO", "LIBRO", "VOLUMEN", "PAGINA", "PARTE"),
    "deu": (
        "KAPITEL", "BAND", "SEITE", "TEIL", "BUCH", "ABSCHNITT",
        "INHALT", "VORWORT", "ANHANG", "REGISTER",
    ),
    "ita": ("CAPITOLO", "LIBRO", "VOLUME", "PAGINA", "PARTE", "SEZIONE"),
    "por": ("CAPITULO", "LIVRO", "VOLUME", "PAGINA", "PARTE", "SECCAO"),
    "rus": ("ГЛАВА", "КНИГА", "ТОМ", "ЧАСТЬ", "РАЗДЕЛ"),
    "zho": (),
    "jpn": (),
    "ara": (),
}

SCANNER_BOILERPLATE_MARKERS = (
    "internet archive",
    "archive.org",
    "digitized by google",
    "hathitrust digital library",
    "google books",
    "canadian institute for historical microreproductions",
    "historical microreproductions",
    "institut canadien de microreproductions",
    "microfilm edition",
    "photographic sciences corporation",
    "image evaluation",
    "bibliographically unique",
    "tight binding",
    "cause shadows",
    "original copies",
    "images appearing",
)


@dataclass(frozen=True)
class CleaningConfig:
    """Controls the conservative transformations applied before NER."""

    minimum_lines_for_margin_checks: int = 8
    maximum_margin_lines_to_remove: int = 2
    merge_line_break_hyphens: bool = True
    remove_zero_width_characters: bool = True


DEFAULT_CLEANING_CONFIG = CleaningConfig()
