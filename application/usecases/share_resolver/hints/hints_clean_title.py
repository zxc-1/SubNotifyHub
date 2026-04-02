# -*- coding: utf-8 -*-
"""Extract a clean (title, year) pair from noisy forwarded/caption text.

Forwarded TG cards often contain noise (channels, tags, ads, emoji, etc.)
that pollutes TMDB search hints and can cause wrong matches or weak candidates.

We conservatively extract an additional high-confidence hint in the form:
  "<title> (<year>)"

If confidence is low, we return None and callers should fall back to legacy hints.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Optional

from core.suppress import suppress

_YEAR_RE = re.compile(r"(19\d{2}|20\d{2})")

# Obvious noise keywords in TG forwarded cards
_DROP_KEYWORDS = (
    "频道",
    "投稿",
    "搜索",
    "机场",
    "公费",
    "备用网址",
    "推广",
    "福利",
    "客服",
    "加群",
)

_FIELD_PREFIX = re.compile(r"^\s*(评分|类型|主演|标签|简介|豆瓣|TMDB)\b")


def _nfkc(s: str) -> str:
    try:
        return unicodedata.normalize("NFKC", s)
    except Exception as e:
        # Never silently swallow: normalization failures should be observable.
        suppress(site="share_resolver/hints_clean_title:nfkc", exc=e, fallback=None)
        return s


def _strip_emoji_and_symbols(s: str) -> str:
    """Remove most emoji/symbol characters to stabilize parsing."""
    out = []
    for ch in s:
        cat = unicodedata.category(ch)
        # So: Symbol, Other (most emoji)
        # Sk: Symbol, Modifier
        # Cf: Format (ZWJ etc)
        if cat in {"So", "Sk", "Cf"}:
            continue
        out.append(ch)
    return "".join(out)


def _collapse_spaces(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def _looks_like_noise_line(raw: str) -> bool:
    s = (raw or "").strip()
    if not s:
        return True
    low = s.lower()
    if "http://" in low or "https://" in low or "t.me/" in low or "tg://" in low:
        return True
    if s.startswith("#"):
        return True
    # short @channel/@bot lines are almost always noise
    if "@" in s and len(s) <= 96:
        return True
    for kw in _DROP_KEYWORDS:
        if kw in s:
            return True
    # remove leading emoji before checking field prefixes
    t = _strip_emoji_and_symbols(s)
    if _FIELD_PREFIX.search(t):
        return True
    # tag-style: contains many # or @
    if s.count("#") >= 2 or s.count("@") >= 2:
        return True
    return False


def _normalize_title(title: str) -> str:
    t = _nfkc(title)
    t = _strip_emoji_and_symbols(t)
    # Drop common brackets
    t = re.sub(r"[\[\]【】()（）<>《》『』「」]", " ", t)
    # Normalize separators
    t = re.sub(r"[|·•:_\-]+", " ", t)
    t = re.sub(r"[.]{2,}", " ", t)
    return _collapse_spaces(t)


def _has_cjk(s: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", s or ""))


_SHORT_EN_STOP = {
    "cow",
    "it",
    "up",
    "her",
    "him",
    "us",
    "one",
    "red",
    "man",
}


@dataclass
class CleanTitleResult:
    title: str
    year: Optional[int]
    conf: float
    source_line: str
    media_hint: Optional[str] = None  # "movie" | "tv" | None
    dropped_lines: int = 0


def _detect_media_hint(lines: list[str]) -> Optional[str]:
    for ln in lines[:30]:
        lowered = ln.lower()
        if "电影" in ln or "movie" in lowered:
            return "movie"
        if "电视剧" in ln or "剧集" in ln or "tv" in lowered:
            return "tv"
    return None


def _score_title_confidence(title: str, line: str) -> float:
    conf = 0.25 + 0.35
    tlen = len(title)
    if 2 <= tlen <= 16:
        conf += 0.2
    elif 17 <= tlen <= 40:
        conf += 0.1
    else:
        conf -= 0.15

    has_cjk = _has_cjk(title)
    if has_cjk:
        conf += 0.2
    else:
        low = title.lower().strip()
        if len(low) <= 3:
            conf -= 0.35
        if low in _SHORT_EN_STOP:
            conf -= 0.25

    if line.count("@") >= 1 or line.count("#") >= 1:
        conf -= 0.1
    return max(0.0, min(1.0, conf))


def _build_candidate(line: str, media_hint: Optional[str], dropped: int) -> Optional[CleanTitleResult]:
    ln2 = _strip_emoji_and_symbols(line)
    match = _YEAR_RE.search(ln2)
    if not match:
        return None

    year = int(match.group(1))
    prefix = ln2[: match.start()].strip()
    prefix = re.sub(r"[\-–—|·•:_\s]+$", "", prefix).strip()
    title = _normalize_title(prefix)
    if not title:
        return None

    return CleanTitleResult(
        title=title,
        year=year,
        conf=_score_title_confidence(title, line),
        source_line=line.strip(),
        media_hint=media_hint,
        dropped_lines=dropped,
    )


def extract_clean_title_year_from_message(text: str, *, min_conf: float = 0.65) -> Optional[CleanTitleResult]:
    """Return a clean title/year candidate from noisy message text.

    Conservative: returns None if confidence is below min_conf.
    """
    raw = (text or "").strip()
    if not raw:
        return None
    raw = _nfkc(raw)

    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    if not lines:
        return None

    media_hint = _detect_media_hint(lines)

    best: Optional[CleanTitleResult] = None
    dropped = 0

    for ln in lines[:30]:
        if _looks_like_noise_line(ln):
            dropped += 1
            continue
        cand = _build_candidate(ln, media_hint, dropped)
        if cand is None:
            continue
        if best is None or cand.conf > best.conf:
            best = cand

    if best is None:
        return None
    if best.conf < min_conf:
        return None
    return best
