from __future__ import annotations

import hashlib
import math
import re
from html.parser import HTMLParser
from typing import Any, Iterable, Optional

from core.logging import get_biz_logger_adapter

from . import parser_extract
from .client import validate_page_response
from .models import HotlistItem, HotlistResult
from .parser_subject_ops import _find_next_data_json, _strip_tags
from .request_control import DoubanFetchError
from .utils import canonical_list_url, extract_list_key, extract_subject_id, safe_float

logger = get_biz_logger_adapter(__name__)


def _walk_find_items(obj: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def _walk(x: Any) -> None:
        if x is None:
            return
        if isinstance(x, dict):
            try:
                url = x.get("url") or x.get("uri") or x.get("link")
                if url and isinstance(url, str) and "/subject/" in url:
                    title = x.get("title") or x.get("name") or x.get("subject_title")
                    if title is not None:
                        out.append(x)
            except (ValueError, TypeError, AttributeError, KeyError) as e:
                logger.warn_once(
                    f"⚠️ 非关键异常已忽略：候选字典检查失败（已忽略） - 原因={type(e).__name__}。"
                    "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                )
            for v in x.values():
                _walk(v)
            return
        if isinstance(x, list):
            for it in x:
                _walk(it)

    _walk(obj)
    return out


def _extract_hotlist_list_key(list_url: str) -> str:
    list_key = extract_list_key(list_url)
    if list_key:
        return list_key
    try:
        m = re.search(r"/subject_collection/([0-9A-Za-z_-]+)", str(list_url or ""))
    except (ValueError, TypeError, AttributeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：list_key 提取失败（已忽略） - list_url={list_url}, 原因={type(e).__name__}。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return ""
    return str(m.group(1)) if m else ""


def _extract_hotlist_title_from_html(html: str) -> str:
    try:
        mt = re.search(r"(?is)<title>(.*?)</title>", html or "")
    except (ValueError, TypeError, AttributeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：标题提取失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return ""
    return _strip_tags(mt.group(1) or "") if mt else ""


def _resolve_next_data_root(data: dict[str, Any]) -> dict[str, Any]:
    try:
        root = (data.get("props") or {}).get("pageProps") or data
    except (ValueError, TypeError, AttributeError, KeyError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：pageProps 提取失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return data
    return root if isinstance(root, dict) else data


def _extract_cover_url(payload: dict[str, Any]) -> Optional[str]:
    for k in ("cover", "cover_url", "pic", "image"):
        v = payload.get(k)
        if isinstance(v, str) and v.startswith("http"):
            return v
        if not isinstance(v, dict):
            continue
        for kk in ("url", "large", "normal"):
            vv = v.get(kk)
            if isinstance(vv, str) and vv.startswith("http"):
                return vv
    return None


def _extract_json_item_rating(payload: dict[str, Any]) -> Optional[float]:
    for k in ("rating", "score", "rate"):
        value = payload.get(k)
        if isinstance(value, dict):
            value = value.get("value") if value.get("value") is not None else value.get("score")
        if value is not None and not isinstance(value, bool):
            rating = safe_float(value)
            return rating if rating is not None and math.isfinite(rating) else None
    return None


def _map_json_hotlist_item(idx: int, payload: dict[str, Any]) -> Optional[HotlistItem]:
    return _map_api_hotlist_item(start=0, idx=idx, payload=payload)


def _validate_hotlist_response(data: Any) -> None:
    if not isinstance(data, dict) or data.get("error") or data.get("errors") or data.get("code") not in (None, 0, 200) or data.get("success") is False:
        raise DoubanFetchError("invalid_payload")


def _next_data_collection_root(html: str) -> Optional[dict[str, Any]]:
    data = _find_next_data_json(html or "")
    if not isinstance(data, dict):
        return None
    root = _resolve_next_data_root(data)
    _validate_hotlist_response(root)
    if not {"items", "subject_collection_items"}.intersection(root):
        if "subject_collection" in root:
            raise DoubanFetchError("invalid_payload")
        return None
    return root


def _parse_hotlist_items_from_next_data(html: str) -> tuple[list[HotlistItem], str]:
    root = _next_data_collection_root(html)
    if root is None:
        return [], ""

    # An explicit collection items container distinguishes a list from incidental links.
    raw = _iter_api_raw_items(root)
    items: list[HotlistItem] = []
    for idx, payload in enumerate(raw):
        item = _map_json_hotlist_item(idx, payload)
        if item is None:
            raise DoubanFetchError("invalid_payload")
        items.append(item)
    sc = root.get("subject_collection")
    title = str(sc.get("name") or sc.get("title") or "").strip() if isinstance(sc, dict) else ""
    return items, title


class _HotlistHTMLParser(HTMLParser):
    """Read subject anchors only while inside an identified collection container."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, bool]] = []
        self.anchor: dict[str, Any] | None = None
        self.items: list[HotlistItem] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        classes = f"{values.get('id') or ''} {values.get('class') or ''}"
        container = bool(re.search(r"(?:subject[-_]list|subject_collection|subject-collection|doulist|chart-list)", classes))
        inside = container or any(active for _, active in self.stack)
        if tag == "a" and inside:
            url = str(values.get("href") or "")
            sid = extract_subject_id(url)
            if sid:
                self.anchor = {
                    "id": sid,
                    "url": url if url.startswith("http") else f"https://movie.douban.com{url}",
                    "title": values.get("title") or "",
                    "text": [],
                    "year": values.get("data-year"),
                    "type": values.get("data-type"),
                    "rating": values.get("data-rating"),
                }
        elif tag == "img" and self.anchor and not self.anchor["title"]:
            self.anchor["title"] = values.get("alt") or ""
        if tag not in {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}:
            self.stack.append((tag, inside))

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self.anchor:
            payload = self.anchor
            payload["title"] = " ".join(payload["text"]).strip() or payload["title"]
            item = _map_api_hotlist_item(start=0, idx=len(self.items), payload=payload)
            if item is None:
                raise DoubanFetchError("invalid_payload")
            self.items.append(item)
            self.anchor = None
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                break

    def handle_data(self, data: str) -> None:
        if self.anchor:
            self.anchor["text"].append(data)


def _parse_hotlist_items_from_html(html: str) -> list[HotlistItem]:
    root = _next_data_collection_root(html)
    if root is not None and not _iter_api_raw_items(root):
        return []
    document = _HotlistHTMLParser()
    document.feed(html or "")
    document.close()
    if not document.items or document.anchor or any(active for _, active in document.stack):
        raise DoubanFetchError("invalid_payload")
    return document.items[:60]


def _dedupe_hotlist_items(items: Iterable[HotlistItem]) -> list[HotlistItem]:
    uniq: list[HotlistItem] = []
    seen: set[str] = set()
    for idx, it in enumerate(items, start=1):
        sid = str(it.subject_id or "")
        if not sid or sid in seen:
            continue
        seen.add(sid)
        if it.rank is None:
            it.rank = idx
        uniq.append(it)
    return uniq


def parse_hotlist_page(list_url: str, html: str) -> HotlistResult:
    validate_page_response(html)
    list_key = _extract_hotlist_list_key(list_url)
    can_url = canonical_list_url(list_key) if list_key else str(list_url or "")
    items, title = parser_extract.extract_page_items(html)
    if not title:
        title = f"Douban Hotlist {list_key}" if list_key else "Douban Hotlist"
    return HotlistResult(list_key=list_key, list_url=can_url, list_title=title, items=_dedupe_hotlist_items(items))


def _extract_api_title(data: Any, list_key: str) -> str:
    if isinstance(data, dict):
        sc = data.get("subject_collection")
        if isinstance(sc, dict):
            title = str(sc.get("name") or sc.get("title") or "").strip()
            if title:
                return title
    return f"Douban Hotlist {list_key}" if list_key else "Douban Hotlist"


def _iter_api_raw_items(data: Any) -> list[dict[str, Any]]:
    _validate_hotlist_response(data)
    raw_items = data.get("subject_collection_items") if "subject_collection_items" in data else data.get("items")
    if not isinstance(raw_items, list) or any(not isinstance(it, dict) for it in raw_items):
        raise DoubanFetchError("invalid_payload")
    return raw_items


def _trusted_year(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return None
    text = str(value).strip()
    return int(text) if re.fullmatch(r"\d{4}", text) and 1800 <= int(text) <= 2199 else None


def _trusted_media_type(value: Any) -> Optional[str]:
    normalized = str(value or "").strip().lower()
    return {"movie": "movie", "film": "movie", "tv": "tv", "tvshow": "tv", "tv_series": "tv", "tvseries": "tv"}.get(normalized)


def _map_api_hotlist_item(*, start: int, idx: int, payload: dict[str, Any]) -> Optional[HotlistItem]:
    subj = payload.get("subject") if isinstance(payload.get("subject"), dict) else payload
    if isinstance(subj.get("item"), dict):
        subj = subj["item"]
    sid = str(subj.get("id") or subj.get("subject_id") or subj.get("sid") or "").strip()
    if not sid:
        sid = extract_subject_id(str(subj.get("url") or subj.get("uri") or "").strip())
    if not re.fullmatch(r"\d{1,12}", sid):
        return None
    url = str(subj.get("url") or subj.get("uri") or "").strip() or f"https://movie.douban.com/subject/{sid}/"
    title = str(subj.get("title") or subj.get("name") or "").strip()
    if not title:
        return None
    return HotlistItem(
        subject_id=sid,
        title=title,
        url=url,
        rating=_extract_json_item_rating(subj),
        cover=_extract_cover_url(subj),
        rank=int(start or 0) + idx + 1,
        year=_trusted_year(subj.get("year")),
        media_type=_trusted_media_type(subj.get("type") or subj.get("media_type")),
    )


def parse_hotlist_api_items(*, list_key: str, list_url: str, data: Any, start: int = 0) -> HotlistResult:
    lk = str(list_key or "").strip()
    can_url = canonical_list_url(lk) if lk else str(list_url or "")
    title = parser_extract.extract_api_title(data, lk)
    items: list[HotlistItem] = []
    for idx, payload in enumerate(parser_extract.iter_api_raw_items(data)):
        item = parser_extract.map_api_hotlist_item(start=int(start or 0), idx=idx, payload=payload)
        if item is None:
            raise DoubanFetchError("invalid_payload")
        items.append(item)
    return HotlistResult(list_key=lk, list_url=can_url, list_title=title, items=_dedupe_hotlist_items(items))


def compute_items_hash(items: Iterable[HotlistItem]) -> str:
    try:
        s = "|".join([str(it.subject_id) for it in items if it and it.subject_id])
        return hashlib.sha1(s.encode("utf-8", errors="ignore")).hexdigest()
    except (ValueError, TypeError, AttributeError) as e:
        logger.warn_once(
            f"⚠️ 非关键异常已忽略：哈希计算失败（已忽略） - 原因={type(e).__name__}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        )
        return ""


__all__ = [
    "_dedupe_hotlist_items",
    "_extract_api_title",
    "_extract_hotlist_list_key",
    "_extract_hotlist_title_from_html",
    "_iter_api_raw_items",
    "_map_api_hotlist_item",
    "_parse_hotlist_items_from_html",
    "_parse_hotlist_items_from_next_data",
    "compute_items_hash",
    "parse_hotlist_api_items",
    "parse_hotlist_page",
]
