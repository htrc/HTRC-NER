"""Mention-level entity records prepared for safe export."""

import hashlib
from dataclasses import dataclass
from typing import Iterable

from .recognizer import EntityMention


@dataclass(frozen=True)
class EntityRecord:
    """One named entity mention associated with its source page."""

    page_seq: str
    entity: str
    entity_type: str


def build_page_records(
    htid: str,
    page_seq: str,
    mentions: Iterable[EntityMention],
) -> list[EntityRecord]:
    """Create one row per mention without preserving textual mention order."""
    indexed_mentions = list(enumerate(mentions))
    indexed_mentions.sort(
        key=lambda item: _mention_order_key(
            htid,
            page_seq,
            item[0],
            item[1],
        )
    )
    return [
        EntityRecord(
            page_seq=page_seq,
            entity=mention.text,
            entity_type=mention.entity_type,
        )
        for _, mention in indexed_mentions
    ]


def _mention_order_key(
    htid: str,
    page_seq: str,
    original_index: int,
    mention: EntityMention,
) -> bytes:
    value = "\0".join(
        (
            htid,
            page_seq,
            str(original_index),
            mention.text,
            mention.entity_type,
        )
    )
    return hashlib.sha256(value.encode("utf-8")).digest()
