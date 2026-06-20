from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

_BTIH_RE = re.compile(r"btih:([a-fA-F0-9]{40}|[A-Za-z2-7]{32})")
_TID_QUERY_RE = re.compile(r"[?&]tid=(\d+)")
_THREAD_RE = re.compile(r"thread-(\d+)-")
_T66Y_HTML_RE = re.compile(r"/(\d+)\.html(?:$|[?#])")
_T66Y_READ_RE = re.compile(r"[?&]tid=(\d+)")
_KNOWN_TID_SOURCES = {"x1080x", "sehuatang", "t66y"}


@dataclass(frozen=True, slots=True)
class ArticleIdentity:
    source: str
    source_tid: int | None
    canonical_detail_url: str | None
    magnet_hash: str | None


def extract_magnet_hash(value: Any) -> str | None:
    match = _BTIH_RE.search(str(value or ""))
    return match.group(1).lower() if match else None


def _parse_int_tid(value: Any) -> int | None:
    text = str(value or "").strip()
    return int(text) if text.isdigit() else None


def parse_source_tid(source: str, *, external_id: Any, detail_url: Any, raw: dict[str, Any] | None) -> int | None:
    source_name = str(source or "").strip().lower()
    raw = raw or {}
    for key in ("tid", "source_tid", "thread_tid"):
        if key in raw:
            tid = _parse_int_tid(raw.get(key))
            if tid is not None:
                return tid

    if source_name not in _KNOWN_TID_SOURCES:
        return None

    tid = _parse_int_tid(external_id)
    if tid is not None:
        return tid

    text = str(detail_url or "").strip()
    if source_name in {"x1080x", "sehuatang"}:
        match = _TID_QUERY_RE.search(text) or _THREAD_RE.search(text)
        return int(match.group(1)) if match else None
    if source_name == "t66y":
        match = _T66Y_HTML_RE.search(text) or _T66Y_READ_RE.search(text)
        return int(match.group(1)) if match else None
    return None


def canonical_detail_url(source: str, detail_url: Any, *, external_id: Any = "") -> str | None:
    url = str(detail_url or "").strip()
    if not url:
        return None

    source_name = str(source or "").strip().lower()
    parsed = urlparse(url)
    tid = parse_source_tid(source_name, external_id=external_id, detail_url=url, raw={})
    if source_name in {"x1080x", "sehuatang"} and tid:
        query = urlencode({"mod": "viewthread", "tid": str(tid)})
        return urlunparse((parsed.scheme, parsed.netloc, "/forum.php", "", query, ""))
    if source_name == "t66y":
        return urlunparse((parsed.scheme, parsed.netloc, parsed.path, "", parsed.query, ""))

    cleaned_query = urlencode({key: values[-1] for key, values in parse_qs(parsed.query).items() if key not in {"page", "extra"}})
    return urlunparse((parsed.scheme, parsed.netloc, parsed.path, "", cleaned_query, ""))


def build_article_identity(*, source: str, external_id: Any, detail_url: Any, magnet: Any, raw: dict[str, Any] | None) -> ArticleIdentity:
    return ArticleIdentity(
        source=str(source or "").strip(),
        source_tid=parse_source_tid(source, external_id=external_id, detail_url=detail_url, raw=raw or {}),
        canonical_detail_url=canonical_detail_url(source, detail_url, external_id=external_id),
        magnet_hash=extract_magnet_hash(magnet),
    )
