from __future__ import annotations

import re
from typing import Any

_FC2_RE = re.compile(r"\bFC2[\s_-]*(?:PPV[\s_-]*)?(\d{5,9})\b", re.IGNORECASE)
_STANDARD_RE = re.compile(r"\b([A-Z]{2,8})[\s_-]*(\d{2,6})\b", re.IGNORECASE)
_TITLE_NOISE_RE = re.compile(
    r"\b(?:4k|8k|2160p|1080p|720p|480p|uhd|fhd|hd|uncensored)\b|中文字幕|中字|字幕|无码",
    re.IGNORECASE,
)


def extract_number(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return ""

    fc2_match = _FC2_RE.search(text)
    if fc2_match:
        return f"FC2-PPV-{fc2_match.group(1)}"

    standard_match = _STANDARD_RE.search(text)
    if not standard_match:
        return ""
    prefix = standard_match.group(1).upper()
    digits = standard_match.group(2)
    if prefix == "FC":
        return ""
    return f"{prefix}-{digits}"


def _clean_title_key(value: Any) -> str:
    text = str(value or "").strip()
    text = _TITLE_NOISE_RE.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def group_key_for_article(*, number: object = "", title: object = "") -> str:
    normalized_number = extract_number(number)
    if normalized_number:
        return f"n:{normalized_number.lower()}"

    title_number = extract_number(title)
    if title_number:
        return f"n:{title_number.lower()}"

    return f"t:{_clean_title_key(title)}"
