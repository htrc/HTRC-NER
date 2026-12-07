"""Conservative page cleanup performed before named entity recognition."""

from __future__ import annotations

from functools import lru_cache
import re

from .config import (
    DEFAULT_CLEANING_CONFIG,
    SCANNER_BOILERPLATE_MARKERS,
    CleaningConfig,
)


LINE_BREAK_HYPHEN_PATTERN = re.compile(
    r"(?<=\w)-[ \t]*\r?\n[ \t]*(?=\w)",
    re.UNICODE,
)
ZERO_WIDTH_PATTERN = re.compile(r"[\u200B\u200C\u200D\uFEFF]")
DIGIT_PUNCTUATION_PATTERN = re.compile(r"[\d\-.\[\]]")
ROMAN_NUMERAL_PATTERN = re.compile(r"[MDCLXVI]+")


def is_scanner_boilerplate_page(text: str) -> bool:
    """Return whether a page contains a high-confidence scanner marker."""
    folded_text = text.casefold()
    return any(marker in folded_text for marker in SCANNER_BOILERPLATE_MARKERS)


def is_likely_margin_line(
    line: str,
    header_keywords: tuple[str, ...] = (),
) -> bool:
    """Identify a likely header or footer without examining body lines."""
    stripped = line.strip()
    if not stripped:
        return False

    uppercase = stripped.upper()
    digit_punctuation = DIGIT_PUNCTUATION_PATTERN.findall(stripped)
    compact_length = len(stripped.replace(" ", ""))
    if compact_length and len(digit_punctuation) / compact_length >= 0.7:
        return True

    if ROMAN_NUMERAL_PATTERN.fullmatch(uppercase.strip(". ")):
        return True

    keyword_pattern = _header_keyword_pattern(header_keywords)
    return keyword_pattern is not None and keyword_pattern.match(uppercase) is not None


def _strip_page_margins(
    lines: list[str],
    config: CleaningConfig,
    header_keywords: tuple[str, ...],
) -> list[str]:
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()

    if len(lines) < config.minimum_lines_for_margin_checks:
        return lines

    for _ in range(config.maximum_margin_lines_to_remove):
        if lines and is_likely_margin_line(lines[0], header_keywords):
            lines.pop(0)
        else:
            break

    for _ in range(config.maximum_margin_lines_to_remove):
        if lines and is_likely_margin_line(lines[-1], header_keywords):
            lines.pop()
        else:
            break

    return lines


def clean_page_text(
    text: str,
    config: CleaningConfig = DEFAULT_CLEANING_CONFIG,
    *,
    check_scanner_boilerplate: bool = True,
    header_keywords: tuple[str, ...] = (),
) -> str | None:
    """Prepare one page for NER while preserving case, punctuation, and numbers."""
    if check_scanner_boilerplate and is_scanner_boilerplate_page(text):
        return None

    lines = _strip_page_margins(text.splitlines(), config, header_keywords)
    cleaned = "\n".join(lines)

    if config.merge_line_break_hyphens:
        cleaned = LINE_BREAK_HYPHEN_PATTERN.sub("", cleaned)
    if config.remove_zero_width_characters:
        cleaned = ZERO_WIDTH_PATTERN.sub("", cleaned)

    cleaned = cleaned.strip()
    return cleaned or None


@lru_cache(maxsize=None)
def _header_keyword_pattern(keywords: tuple[str, ...]):
    if not keywords:
        return None
    alternatives = "|".join(re.escape(keyword) for keyword in keywords)
    return re.compile(rf"^(?:{alternatives})\b")
