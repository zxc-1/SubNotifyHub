from __future__ import annotations

import re
import threading
from typing import Any, List, Optional

from domain.models import LocalMeta, NfoMeta
from domain.utils.code import (
    CODE_PATTERN,  # re-export for backward compat
    extract_code,  # re-export for backward compat
)
from settings.runtime import get_settings
from settings.urls import get_douban_search_url

__all__ = [
    "CODE_PATTERN",
    "extract_code",
    "fmt_size",
    "guess_actresses_from_path",
    "build_douban_link",
    "extract_tmdb_id_from_path",
    "is_adult_content",
]


def _to_int(val: Any, default: int = 0) -> int:
    """安全转换为整数"""
    if val is None:
        return default
    try:
        return int(val)
    except (ValueError, TypeError):
        return default


# ===================== TMDB ID（路径标记兜底） =====================

_TMDBID_PATTERNS = [
    # [tmdbid=123456]
    re.compile(r"\[\s*tmdbid\s*=\s*(\d{1,10})\s*\]", re.IGNORECASE),
    # tmdbid=123456 / tmdbid-123456 / tmdbid:123456
    re.compile(r"(?:^|[\s\/\\\[\(])tmdbid\s*[:=_\-]\s*(\d{1,10})(?:$|[\s\/\\\]\)])", re.IGNORECASE),
    # tmdb=123456 / tmdb-123456
    re.compile(r"(?:^|[\s\/\\\[\(])tmdb\s*[:=_\-]\s*(\d{1,10})(?:$|[\s\/\\\]\)])", re.IGNORECASE),
]


def extract_tmdb_id_from_path(path: Optional[str]) -> Optional[str]:
    """Extract TMDB ID from common path markers.

    Conservative by design: only accept explicit numeric markers.

    Examples:
      - /Movies/Some.Title.[tmdbid=1640489]/file.mkv
      - /Movies/Some.Title.tmdbid-1640489/file.mkv
    """
    if not path:
        return None
    s = str(path).replace("\\", "/")
    for pat in _TMDBID_PATTERNS:
        m = pat.search(s)
        if m:
            return m.group(1)
    return None


# ===================== 番号 & 语言 =====================


def fmt_size(size_bytes: Optional[int]) -> str:
    if not size_bytes or size_bytes <= 0:
        return "未知大小"
    kb = size_bytes / 1024
    mb = kb / 1024
    gb = mb / 1024
    if gb >= 1:
        return f"{gb:.2f} GB"
    if mb >= 1:
        return f"{mb:.2f} MB"
    return f"{kb:.2f} KB"


def guess_actresses_from_path(path: Optional[str]) -> List[str]:
    """
    从路径猜演员：
    常见整理习惯：/actress1,actress2/ABP-123/xxx.mkv
    """
    if not path:
        return []
    norm = path.replace("\\", "/")
    parts = [p for p in norm.split("/") if p]
    if len(parts) < 2:
        return []
    folder = parts[-2]
    candidates = re.split(r"[,&、，/]", folder)
    return [c.strip() for c in candidates if c.strip()]


def build_douban_link(title: Optional[str], year: Optional[int]) -> Optional[str]:
    if not title:
        return None
    return get_douban_search_url(title, year)


# ===================== 成人判定（2.0.0） =====================

_ADULT_OVRD_LOCK = threading.Lock()
_ADULT_OVRD_SIG = None
_ADULT_OVRD_CACHE = None


def _get_adult_overrides():
    """Return cached, lowercased adult override settings.

    Under high notification volume, rebuilding these sets per-item creates
    avoidable GC churn. We memoize them and refresh when underlying settings
    change.
    """
    global _ADULT_OVRD_SIG, _ADULT_OVRD_CACHE
    s = get_settings()
    sig = (
        tuple(s.ADULT_IGNORE_LIBRARIES or []),
        tuple(s.ADULT_FORCE_LIBRARIES or []),
        tuple(s.ADULT_IGNORE_PATH_PREFIXES or []),
        tuple(s.ADULT_FORCE_PATH_PREFIXES or []),
    )
    with _ADULT_OVRD_LOCK:
        if _ADULT_OVRD_CACHE is not None and _ADULT_OVRD_SIG == sig:
            return _ADULT_OVRD_CACHE

        ignore_libs_lc = {str(x).strip().lower() for x in (s.ADULT_IGNORE_LIBRARIES or []) if str(x).strip()}
        force_libs_lc = {str(x).strip().lower() for x in (s.ADULT_FORCE_LIBRARIES or []) if str(x).strip()}

        def _norm_prefix(p: str) -> str:
            return str(p or "").replace("\\", "/").strip().lower()

        ignore_prefixes_lc = [_norm_prefix(x) for x in (s.ADULT_IGNORE_PATH_PREFIXES or []) if _norm_prefix(x)]
        force_prefixes_lc = [_norm_prefix(x) for x in (s.ADULT_FORCE_PATH_PREFIXES or []) if _norm_prefix(x)]

        _ADULT_OVRD_SIG = sig
        _ADULT_OVRD_CACHE = (ignore_libs_lc, force_libs_lc, ignore_prefixes_lc, force_prefixes_lc)
        return _ADULT_OVRD_CACHE


RATING_HINTS = ("18+", "R18", "JP-18+", "X18", "NC-17")
AV_WEBSITE_HINTS = (
    "javdb.com",
    "javlibrary.com",
    "r18.com",
    "dmm.co.jp",
    "fanza",
    "xvideos.com",
    "xhamster.com",
    "pornhub.com",
    "xnxx.com",
    "redtube.com",
)
TAG_HINTS = ("adult", "porn", "色情", "里番", "无码", "有码", "hentai", "nsfw", "fc2", "ppv", "onlyfans", "麻豆", "madou", "av女优")
PATH_HINTS = ("成人", "里番", "无码", "有码", "jav", "hentai", "fc2", "ppv", "onlyfans", "麻豆", "madou")
PATH_WORD_HINTS = ("porn", "hentai", "jav", "adult", "fc2", "ppv", "onlyfans")


def _adult_override_decision(path: Optional[str], library_name: Optional[str]) -> Optional[bool]:
    ignore_libs_lc, force_libs_lc, ignore_prefixes_lc, force_prefixes_lc = _get_adult_overrides()
    lib = str(library_name or "").strip().lower()
    if lib in ignore_libs_lc:
        return False
    if lib in force_libs_lc:
        return True

    norm_path = str(path or "").replace("\\", "/").lower()
    if norm_path and any(norm_path.startswith(prefix) for prefix in ignore_prefixes_lc):
        return False
    if norm_path and any(norm_path.startswith(prefix) for prefix in force_prefixes_lc):
        return True
    return None


def _rating_forces_adult(local: LocalMeta, extra_nfo: Optional[NfoMeta]) -> bool:
    rating_fields: List[str] = []
    if local.mpaa:
        rating_fields.append(local.mpaa)
    if extra_nfo and extra_nfo.mpaa:
        rating_fields.append(extra_nfo.mpaa)
    return any(any(hint.lower() in value.lower() for hint in RATING_HINTS) for value in rating_fields)


def _website_forces_adult(local: LocalMeta, extra_nfo: Optional[NfoMeta]) -> bool:
    website = (local.website or "").lower()
    if extra_nfo and extra_nfo.website:
        website = extra_nfo.website.lower()
    return any(hint in website for hint in AV_WEBSITE_HINTS)


def _adult_code_score(local: LocalMeta, extra_nfo: Optional[NfoMeta]) -> int:
    code = local.code or (extra_nfo.code if extra_nfo and extra_nfo.code else None)
    return 2 if isinstance(code, str) and CODE_PATTERN.search(code) else 0


def _adult_tag_score(local: LocalMeta, extra_nfo: Optional[NfoMeta]) -> int:
    tags_lower: List[str] = []
    tags_lower.extend([genre.lower() for genre in (local.genres or [])])
    tags_lower.extend([tag.lower() for tag in (local.tags or [])])
    if extra_nfo and extra_nfo.genres:
        tags_lower.extend([genre.lower() for genre in extra_nfo.genres])
    return sum(1 for tag in tags_lower if any(hint in tag for hint in TAG_HINTS))


def _adult_path_score(path: Optional[str]) -> int:
    if not path:
        return 0
    norm_path = path.replace("\\", "/").lower()
    score = 2 if re.search(r"(^|/)(av|jav)(/|$)", norm_path) else 0
    score += sum(1 for kw in PATH_HINTS if kw.lower() in norm_path)
    score += sum(1 for kw in PATH_WORD_HINTS if kw in norm_path)
    return score


def is_adult_content(
    local: LocalMeta,
    path: Optional[str] = None,
    library_name: Optional[str] = None,
    extra_nfo: Optional[NfoMeta] = None,
) -> bool:
    """统一智能成人判定。"""
    override = _adult_override_decision(path, library_name)
    if override is not None:
        return override
    if _rating_forces_adult(local, extra_nfo) or _website_forces_adult(local, extra_nfo):
        return True

    score = _adult_code_score(local, extra_nfo)
    score += _adult_tag_score(local, extra_nfo)
    score += _adult_path_score(path)
    return score >= 3
