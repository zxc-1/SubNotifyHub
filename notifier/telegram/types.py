from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence


@dataclass(frozen=True)
class FormattedText:
    """Prepared notification text for Telegram.

    - plain_full_text: markdown links converted (external-links line only)
    - entities_char_full: char-based entities (offset/length/url) against plain_full_text
    - caption: caption used when sending photo
    - overflow: remaining text to be sent in follow-up messages (chunked)
    - caption_entities_char / overflow_entities_char: sliced entity lists
    """

    plain_full_text: str
    entities_char_full: list[dict]
    caption: str
    overflow: str
    caption_entities_char: list[dict]
    overflow_entities_char: list[dict]


@dataclass(frozen=True)
class TextChunk:
    text: str
    entities: Optional[list[dict]] = None


@dataclass(frozen=True)
class PhotoBytes:
    data: bytes
    filename: str
    content_type: str
