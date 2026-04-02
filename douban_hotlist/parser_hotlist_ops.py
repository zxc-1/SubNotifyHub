from __future__ import annotations

import hashlib
import html as _html
import re
from typing import Any, Iterable, Optional

from core.logging import get_biz_logger_adapter

from . import parser_extract
from .models import HotlistItem, HotlistResult
from .parser_subject_ops import _find_next_data_json, _strip_tags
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
        if payload.get(k) is not None:
            return safe_float(payload.get(k))
    rr = payload.get("rating") or {}
    if isinstance(rr, dict):
        return safe_float(rr.get("value") or rr.get("score"))
    return None


def _map_json_hotlist_item(idx: int, payload: dict[str, Any]) -> Optional[HotlistItem]:
    try:
        u = str(payload.get("url") or payload.get("uri") or payload.get("link") or "")
        sid = extract_subject_id(u)
        if not sid:
            return None
        title = str(payload.get("title") or payload.get("name") or "").strip() or f"subject {sid}"
        return HotlistItem(
            subject_id=sid,
            title=title,
            url=(u if u.startswith("http") else f"https://movie.douban.com/subject/{sid}/"),
            rating=_extract_json_item_rating(payload),
            cover=_extract_cover_url(payload),
            rank=idx + 1,
        )
    except (ValueError, TypeError, AttributeError, KeyError):
        logger.detail("热榜项目解析失败（已跳过）")
        return None


def _parse_hotlist_items_from_next_data(html: str) -> tuple[list[HotlistItem], str]:
    data = _find_next_data_json(html or "")
    if not isinstance(data, dict):
        return [], ""

    title = ""
    items: list[HotlistItem] = []
    try:
        root = _resolve_next_data_root(data)
        seen: set[str] = set()
        for idx, payload in enumerate(_walk_find_items(root)):
            item = _map_json_hotlist_item(idx, payload)
            sid = str(item.subject_id or "") if item else ""
            if not item or not sid or sid in seen:
                continue
            seen.add(sid)
            items.append(item)
        sc = root.get("subject_collection") if isinstance(root, dict) else None
        if isinstance(sc, dict):
            title = str(sc.get("name") or sc.get("title") or "").strip()
    except Exception as e:
        logger.warn_once("豆瓣热榜：解析 __NEXT_DATA__ 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        return [], ""
    return items, title


def _parse_hotlist_items_from_html(html: str) -> list[HotlistItem]:
    items: list[HotlistItem] = []
    seen: set[str] = set()
    for m in re.finditer(r"(?is)<a[^>]{0,800}href=\"([^\"]{1,800}/subject/\d{4,12}/[^\"]*)\"[^>]*>(.*?)</a>", html or ""):
        u = _html.unescape(m.group(1) or "")
        sid = extract_subject_id(u)
        if not sid or sid in seen:
            continue
        seen.add(sid)
        items.append(
            HotlistItem(
                subject_id=sid,
                title=_strip_tags(m.group(2) or "") or f"subject {sid}",
                url=(u if u.startswith("http") else f"https://movie.douban.com{u}"),
                rank=len(items) + 1,
            )
        )
        if len(items) >= 60:
            return items

    for m in re.finditer(r"/subject/(\d{4,12})/", html or ""):
        sid = str(m.group(1))
        if sid in seen:
            continue
        seen.add(sid)
        items.append(
            HotlistItem(
                subject_id=sid,
                title=f"subject {sid}",
                url=f"https://movie.douban.com/subject/{sid}/",
                rank=len(items) + 1,
            )
        )
        if len(items) >= 60:
            break
    return items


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
    if not isinstance(data, dict):
        return []
    raw_items = data.get("subject_collection_items")
    if not isinstance(raw_items, list):
        raw_items = data.get("items")
    if not isinstance(raw_items, list):
        return []
    return [it for it in raw_items if isinstance(it, dict)]


def _map_api_hotlist_item(*, start: int, idx: int, payload: dict[str, Any]) -> Optional[HotlistItem]:
    subj = payload.get("subject") if isinstance(payload.get("subject"), dict) else payload
    sid = str(subj.get("id") or subj.get("subject_id") or subj.get("sid") or "").strip()
    if not sid:
        sid = extract_subject_id(str(subj.get("url") or subj.get("uri") or "").strip())
    if not sid:
        return None
    url = str(subj.get("url") or subj.get("uri") or "").strip() or f"https://movie.douban.com/subject/{sid}/"
    title = str(subj.get("title") or subj.get("name") or "").strip() or f"subject {sid}"
    rating = None
    rr = subj.get("rating")
    if isinstance(rr, dict):
        rating = safe_float(rr.get("value") or rr.get("score"))
    elif rr is not None:
        rating = safe_float(rr)
    return HotlistItem(
        subject_id=sid,
        title=title,
        url=url,
        rating=rating,
        cover=_extract_cover_url(subj),
        rank=int(start or 0) + idx + 1,
    )


def parse_hotlist_api_items(*, list_key: str, list_url: str, data: Any, start: int = 0) -> HotlistResult:
    lk = str(list_key or "").strip()
    can_url = canonical_list_url(lk) if lk else str(list_url or "")
    title = parser_extract.extract_api_title(data, lk)
    items: list[HotlistItem] = []
    try:
        for idx, payload in enumerate(parser_extract.iter_api_raw_items(data)):
            item = parser_extract.map_api_hotlist_item(start=int(start or 0), idx=idx, payload=payload)
            if item:
                items.append(item)
    except Exception as e:
        logger.warn_once("豆瓣热榜：解析 api json 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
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
