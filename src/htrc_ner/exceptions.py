"""Pipeline-specific exceptions with actionable failure messages."""

from __future__ import annotations

from pathlib import Path


class HtrcNerError(RuntimeError):
    """Base class for expected pipeline failures."""


class VolumeReadError(HtrcNerError):
    """Raised when a volume archive cannot be read safely."""


class ZipAccessError(VolumeReadError):
    """Base class for typed ZIP access failures."""

    def __init__(self, zip_path: Path, detail: str):
        self.zip_path = Path(zip_path)
        self.detail = detail
        super().__init__(f"Could not read ZIP '{self.zip_path}': {detail}")


class CorruptZipError(ZipAccessError):
    """Raised when a volume ZIP is structurally corrupt."""


class ZipPermissionError(ZipAccessError):
    """Raised when a worker cannot read a volume ZIP."""


class ZipReadError(ZipAccessError):
    """Raised for other operating-system ZIP failures."""


class ZipNotFoundError(ZipAccessError):
    """Raised when the calculated Pairtree ZIP does not exist."""


class NoTextPagesError(VolumeReadError):
    """Raised when an archive contains no candidate page text files."""


class NoReadablePagesError(VolumeReadError):
    """Raised when every candidate page fails validation or decoding."""


class InvalidVolumeError(HtrcNerError):
    """Raised when one source record is structurally invalid."""


class LanguageResolutionError(HtrcNerError):
    """Raised when the volume language cannot be determined."""


class UnsupportedLanguageError(HtrcNerError):
    """Raised when no configured NER backend can process a language."""

    def __init__(self, language: str, detail: str | None = None):
        self.language = language
        message = f"No configured NER model supports language '{language}'."
        if detail:
            message = f"{message} {detail}"
        super().__init__(message)


class StanzaModelError(HtrcNerError):
    """Raised when the configured Stanza NER model cannot be used."""


class SpacyModelError(HtrcNerError):
    """Raised when the configured spaCy NER model cannot be used."""


class RecognizerOutputError(HtrcNerError):
    """Raised when a recognizer returns an invalid page batch."""


class OutputValidationError(HtrcNerError):
    """Raised when an output file fails its integrity checks."""
