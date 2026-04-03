from __future__ import annotations

import re
import threading
from typing import Any, List, Optional

from domain.utils.code import (
    CODE_PATTERN,  # re-export for backward compat
    extract_code,  # re-export for backward compat
)
from settings.runtime import get_settings
from settings.urls import get_douban_search_url

from domain.models import LocalMeta, NfoMeta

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


def is_adult_content(
    local: LocalMeta,
    path: Optional[str] = None,
    library_name: Optional[str] = None,
    extra_nfo: Optional[NfoMeta] = None,
) -> bool:
    """
    统一智能成人判定：

    1）显式强制覆盖（库名 / 路径前缀）——来自配置：
       - ADULT_FORCE_LIBRARIES / ADULT_IGNORE_LIBRARIES
       - ADULT_FORCE_PATH_PREFIXES / ADULT_IGNORE_PATH_PREFIXES

    2）启发式信号累加：
       - 分级中出现 18+ / R18 / NC-17 等
       - 网站域名包含 javdb/r18/dmm/fanza/主流黄站
       - 番号样式（ABP-123 等）
       - genre/tag 中成人关键词
       - 路径中含 porn/hentai/jav/adult/里番/无码/有码 等
    """

    ignore_libs_lc, force_libs_lc, ignore_prefixes_lc, force_prefixes_lc = _get_adult_overrides()

    # 1. 显式覆盖：库名
    if library_name:
        lib = library_name.strip().lower()
        if lib and lib in ignore_libs_lc:
            return False
        if lib and lib in force_libs_lc:
            return True

    # 1. 显式覆盖：路径前缀
    if path:
        norm_path = path.replace("\\", "/").lower()
        for prefix in ignore_prefixes_lc:
            if norm_path.startswith(prefix):
                return False
        for prefix in force_prefixes_lc:
            if norm_path.startswith(prefix):
                return True

    # 2. 启发式打分
    score = 0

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
    TAG_HINTS = (
        "adult",
        "porn",
        "色情",
        "里番",
        "无码",
        "有码",
        "hentai",
        "nsfw",
        "fc2",
        "ppv",
        "onlyfans",
        "麻豆",
        "madou",
        "av女优",
    )
    PATH_HINTS = ("成人", "里番", "无码", "有码", "jav", "hentai", "fc2", "ppv", "onlyfans", "麻豆", "madou")

    # rating 信号：LocalMeta + NfoMeta
    rating_fields: List[str] = []
    if local.mpaa:
        rating_fields.append(local.mpaa)
    if extra_nfo and extra_nfo.mpaa:
        rating_fields.append(extra_nfo.mpaa)

    for v in rating_fields:
        lv = v.lower()
        if any(h.lower() in lv for h in RATING_HINTS):
            return True

    # 网站域名
    website = (local.website or "").lower()
    if extra_nfo and extra_nfo.website:
        website = extra_nfo.website.lower()
    if any(h in website for h in AV_WEBSITE_HINTS):
        return True

    # 番号
    code = local.code or (extra_nfo.code if extra_nfo and extra_nfo.code else None)
    if isinstance(code, str) and CODE_PATTERN.search(code):
        score += 2

    # genre / tag 成人词
    tags_lower: List[str] = []
    tags_lower.extend([g.lower() for g in (local.genres or [])])
    tags_lower.extend([t.lower() for t in (local.tags or [])])
    if extra_nfo and extra_nfo.genres:
        tags_lower.extend([g.lower() for g in extra_nfo.genres])

    for t in tags_lower:
        if any(h in t for h in TAG_HINTS):
            score += 1
    # 路径信号
    if path:
        norm_path = path.replace("\\", "/").lower()
        # high-precision segment match (avoid avatar)
        if re.search(r"(^|/)(av|jav)(/|$)", norm_path):
            score += 2
        for kw in PATH_HINTS:
            if kw.lower() in norm_path:
                score += 1
        for kw in ("porn", "hentai", "jav", "adult", "fc2", "ppv", "onlyfans"):
            if kw in norm_path:
                score += 1

    return score >= 3
