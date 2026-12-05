"""Admin routes: NSFW BFF (Backend-For-Frontend).

UI 项目位于 ``static/admin_crawler/``，期望的 API 与现有 ``/admin/crawler/*`` 不直接对应。
本模块作为薄适配层，把 UI 的 schema 翻译到现有 ``CrawlerAdminUsecase``。

约定
----
- 路径前缀：``/admin/crawler/api`` 全部 ``Depends(get_admin_user)``
- 数据来源：统一走 ``_uc(request) = build_crawler_admin_usecase(request)``，禁止直连 DB。
  例外：``POST /posters/{id}/external-meta/refresh`` 需要写第三方资料缓存，
  当前作为 BFF 手动刷新门面直接调用 ``services.crawler.external_metadata``。
- 入参形态（来自 ``static/admin_crawler/src/api/client.js`` 的 ``post(path, params, body)``）：
    * ``deliver / remove / toggle / run`` 均为 **query 参数**
    * ``upsert`` 为 **JSON body**
    * ``refresh`` 无参
- 响应形态：本模块**直接返回项目级 envelope** ``{success, data, error}``
  与 ``core/middleware/response_envelope.py`` 兼容，避免被中间件二次包裹丢字段。
  UI ``client.js`` 自动解 envelope（success=True 取 data；失败 throw Error(code+message)）。

字段映射快查
------------
poster (UI)         ←  article row (BFF)
    id              =  row["id"]
    tid             =  row["tid"]
    title           =  row["title"]
    source          =  row["source"]
    section         =  row["section"]
    cover           =  row["cover_url"]            # map_item_row 已生成
    link            =  row["detail_url"]
    status          =  "new" if "undelivered" else row["status"]
    ts (ms)         =  parse(row["created_at"]) * 1000
    desc            =  ""                          # list 不带 raw，详情时再补
    tags            =  extract_tags(title)         # 从 [xxx] 【xxx】 解析

task (UI)           ←  plan row + recent runs
    id              =  plan["id"]
    name            =  plan["name"]
    enabled         =  plan["enabled"]
    sources         =  plan["sources"]
    sections        =  plan["sections"][sources[0]]   # 多源暂只取首个
    keywords        =  plan["keywords"]
    page_limit      =  plan["page_limit"] or 9
    freq            =  cron_to_freq(plan)
    lastRun (ms)    =  current run view started_at
    lastCount       =  current run view saved count
    lastOk          =  latest terminal run is not failed
    runStatus       =  current run status
    healthStatus    =  current UI health status
    spark           =  current run view spark
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import APIRouter, Body, Depends, Query, Request
from fastapi.responses import FileResponse

from core.bool_flags import parse_bool_flag
from crawler.plans.store import _norm_keywords as _store_norm_keywords
from crawler.plugins.source_metadata import build_sources_meta_from_config, clamp_page_limit_for_sources
from crawler.runtime import ensure_pool
from services.crawler.admin_runtime_snapshot import build_ui_config
from services.crawler.admin_usecase_factory import build_crawler_admin_usecase
from services.crawler.delivery_availability import resolve_default_provider
from services.crawler.delivery_target import DeliveryTarget
from services.crawler.external_metadata import refresh_with_fallback
from services.crawler.external_metadata_config import (
    InMemoryExternalMetadataRateLimiter,
    external_metadata_config_from_api,
    external_metadata_config_from_storage,
    external_metadata_config_to_api,
    external_metadata_config_to_storage,
)
from services.crawler.external_metadata_registry import (
    ExternalMetadataProviderError,
    ProviderChainContext,
    chain_for_context,
    get_external_metadata_fetcher,
    registered_provider_names,
)
from services.crawler.external_search_config import normalize_search_providers, search_providers_from_storage, search_providers_to_storage
from services.crawler.run_view_service import build_task_run_view

from .routes_base import get_admin_user
from .routes_crawler_preview_api import preview_proxy_urls

router = APIRouter(prefix="/admin/crawler/api", tags=["crawler"])

# P0 首版使用进程内 limiter，依赖单容器 + APP_ROLE=all +
# uvicorn --workers 1 + 当前进程单实例；多 worker/多副本必须迁 DB/KV。
_EXTERNAL_METADATA_RATE_LIMITER = InMemoryExternalMetadataRateLimiter()

# NOTE: ruff(B008) - avoid calling Body() in argument defaults.
_TASK_UPSERT_BODY = Body(default_factory=dict)
_DELIVER_BODY = Body(default_factory=dict)
_SETTINGS_BODY = Body(default_factory=dict)


def _uc(request: Request):
    return build_crawler_admin_usecase(request)


def _safe_int(value: object, *, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------------
# Project envelope helpers
# ---------------------------------------------------------------------------

# 项目级 envelope 中间件（core/middleware/response_envelope.py）会保留
# {"success": bool, "data": ..., "error": ...} 形状（_looks_like_envelope）
# 这样 BFF 才能控制 ok=False 时的 code/message 不丢失。


def ok_envelope(data: Any = None) -> dict[str, Any]:
    return {"success": True, "data": data, "error": None}


def err_envelope(code: str, message: str, *, details: dict[str, Any] | None = None) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if details:
        err["details"] = details
    return {"success": False, "data": None, "error": err}


def _unwrap_uc(resp: dict[str, Any] | None) -> tuple[bool, Any, dict[str, Any]]:
    """把 ``CrawlerAdminUsecase`` 的 ``{ok, data, meta, error}`` 拆开。

    返回 ``(ok, data, error)``。``error`` 形状已与 envelope 对齐。
    """

    if not isinstance(resp, dict):
        return False, None, {"code": "INVALID_RESPONSE", "message": "响应格式异常"}
    if resp.get("ok") is False:
        err = resp.get("error") if isinstance(resp.get("error"), dict) else {}
        code = str(resp.get("code") or err.get("code") or "ERROR")
        message = str(resp.get("message") or err.get("message") or "操作失败")
        out = {"code": code, "message": message}
        if err.get("details") is not None:
            out["details"] = err.get("details")
        return False, None, out
    data = resp.get("data") if "data" in resp else resp
    return True, data, {}


# ---------------------------------------------------------------------------
# Posters helpers
# ---------------------------------------------------------------------------

_TAG_RE = re.compile(r"[\[【]([^\]】]{1,8})[\]】]")


def _extract_tags(title: str) -> list[str]:
    if not title:
        return []
    seen: set[str] = set()
    out: list[str] = []
    for m in _TAG_RE.findall(title):
        token = (m or "").strip()
        if not token or len(token) > 8:
            continue
        if token in seen:
            continue
        seen.add(token)
        out.append(token)
        if len(out) >= 6:
            break
    return out


def _to_ms_ts(value: Any) -> int:
    """ISO 时间字符串 / datetime 转毫秒时间戳；无时区 DB 时间按 UTC 解释。"""

    if value is None:
        return 0
    if isinstance(value, datetime):
        try:
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            return int(value.timestamp() * 1000)
        except (OverflowError, OSError, ValueError):
            return 0
    s = str(value).strip()
    if not s:
        return 0
    s = s.replace(" ", "T")
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp() * 1000)
    except ValueError:
        return 0


def _normalize_status(raw: Any) -> str:
    s = str(raw or "").strip().lower()
    if s in ("delivered", "queued", "failed"):
        return s
    if s in ("", "undelivered", "new", "pending"):
        return "new"
    return s


def _to_bool_flag(value: Any) -> bool:
    return parse_bool_flag(value, default=False)


def _as_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return {}
    return dict(value) if isinstance(value, dict) else {}


def _normalize_title_text(value: Any) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if not text:
        return ""
    text = re.sub(r"\s*-\s*BT综合区论坛\s*-\s*Powered by Discuz!\s*Archiver\s*$", "", text, flags=re.IGNORECASE).strip()
    lowered = text.lower()
    if "archiver" in lowered and any(token in lowered for token in ("x1080x", "agaghhh")):
        return ""
    return text


def _normalize_link_text(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    lowered = text.lower()
    if "archiver=1" in lowered and "viewthread" in lowered:
        parts = urlsplit(text)
        query_items = [(key, val) for key, val in parse_qsl(parts.query, keep_blank_values=True) if key.lower() != "archiver"]
        if query_items:
            return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query_items, doseq=True), parts.fragment))
        return ""
    return text


def _poster_raw(row: dict[str, Any]) -> dict[str, Any]:
    return _as_dict((row or {}).get("raw"))


def _poster_nested_raw(row: dict[str, Any]) -> dict[str, Any]:
    return _as_dict(_poster_raw(row).get("raw"))


def _poster_fetch_meta(row: dict[str, Any]) -> dict[str, Any]:
    raw = _poster_raw(row)
    nested = _poster_nested_raw(row)
    return _as_dict(
        nested.get("fetch_meta")
        or raw.get("fetch_meta")
        or nested.get("detail_fetch_meta")
        or raw.get("detail_fetch_meta")
        or nested.get("archiver_fetch_meta")
        or raw.get("archiver_fetch_meta")
    )


def _poster_title(row: dict[str, Any]) -> str:
    raw = _poster_raw(row)
    nested = _poster_nested_raw(row)
    fetch_meta = _poster_fetch_meta(row)
    for candidate in (
        row.get("title"),
        raw.get("title"),
        raw.get("subject"),
        raw.get("name"),
        nested.get("title"),
        nested.get("subject"),
        fetch_meta.get("challenge_title_after"),
        fetch_meta.get("page_title_after"),
        fetch_meta.get("title_after"),
        fetch_meta.get("title"),
        fetch_meta.get("page_title"),
        fetch_meta.get("challenge_title_before"),
        fetch_meta.get("page_title_before"),
        fetch_meta.get("title_before"),
    ):
        title = _normalize_title_text(candidate)
        if title:
            return title
    return ""


def _poster_link(row: dict[str, Any]) -> str:
    raw = _poster_raw(row)
    nested = _poster_nested_raw(row)
    article_identity = _as_dict(raw.get("article_identity"))
    for candidate in (
        row.get("detail_url"),
        article_identity.get("canonical_detail_url"),
        raw.get("detail_url"),
        nested.get("detail_url"),
        nested.get("fetch_url"),
        raw.get("fetch_url"),
        nested.get("final_url"),
        raw.get("final_url"),
        nested.get("archiver_url"),
        raw.get("archiver_url"),
    ):
        link = _normalize_link_text(candidate)
        if link:
            return link
    return ""


def _to_poster(row: dict[str, Any]) -> dict[str, Any]:
    title = _poster_title(row)
    item_id = row.get("id")
    cover = row.get("cover_url") or ""
    if item_id:
        cover = f"/admin/crawler/api/posters/{item_id}/cover"
    return {
        "id": row.get("id"),
        "tid": row.get("tid"),
        "title": title,
        "source": row.get("source") or "",
        "section": row.get("section") or "",
        "cover": cover,
        "link": _poster_link(row),
        "status": _normalize_status(row.get("status")),
        "ts": _to_ms_ts(row.get("created_at")),
        "desc": _detail_desc(row),
        "tags": _extract_tags(title),
        "number": str(row.get("number") or ""),
        "emby": _to_bool_flag(row.get("emby")),
    }


def _rank_to_bff(value: Any) -> dict[str, Any]:
    rank = _as_dict(value)
    candidates = rank.get("candidates")
    if not isinstance(candidates, list):
        candidates = []
    best_article_id = rank.get("best_article_id")
    if best_article_id is None:
        best_article_id = rank.get("bestArticleId")
    group_key = rank.get("group_key")
    if group_key is None:
        group_key = rank.get("groupKey")
    return {
        "groupKey": str(group_key or ""),
        "bestArticleId": str(best_article_id or ""),
        "candidates": candidates,
    }


def _external_meta_to_bff(value: Any, *, item_id: int, number: str = "") -> dict[str, Any]:
    meta = _as_dict(value)
    status = str(meta.get("status") or "missing").strip() or "missing"
    provider = str(meta.get("provider") or "javdb").strip() or "javdb"
    out = {
        "status": status,
        "provider": provider,
        "title": str(meta.get("title") or ""),
        "releaseDate": str(meta.get("releaseDate") or meta.get("release_date") or ""),
        "runtime": str(meta.get("runtime") or ""),
        "director": str(meta.get("director") or ""),
        "studio": str(meta.get("studio") or ""),
        "label": str(meta.get("label") or ""),
        "series": str(meta.get("series") or ""),
        "actors": list(meta.get("actors") or []),
        "tags": list(meta.get("tags") or []),
        "coverUrl": str(meta.get("coverUrl") or meta.get("cover_url") or ""),
        "summary": str(meta.get("summary") or ""),
        "rating": meta.get("rating"),
        "previewUrls": preview_proxy_urls(item_id, meta.get("previewUrls") or meta.get("preview_urls")),
        "providerUrl": str(meta.get("providerUrl") or meta.get("provider_url") or ""),
        "fetchedAt": str(meta.get("fetchedAt") or meta.get("fetched_at") or ""),
        "expiresAt": str(meta.get("expiresAt") or meta.get("expires_at") or ""),
        "errorMessage": str(meta.get("errorMessage") or meta.get("error_message") or ""),
        "lastRefreshError": str(meta.get("lastRefreshError") or meta.get("last_refresh_error") or ""),
    }
    sample_video_url = str(meta.get("sampleVideoUrl") or meta.get("sample_video_url") or "")
    if sample_video_url:
        out["sampleVideoUrl"] = sample_video_url
    if not number and status == "missing":
        out["errorMessage"] = out["errorMessage"] or ""
    return out


def _clean_desc_text(value: Any, *, title: str = "") -> str:
    text = str(value or "")
    if not text.strip():
        return ""
    lines: list[str] = []
    seen: set[str] = set()
    normalized_title = _normalize_title_text(title)
    for chunk in re.split(r"[\r\n]+", text):
        line = re.sub(r"\s+", " ", chunk).strip()
        if not line:
            continue
        if line in {"论坛", "›", "发片员", "BT综合区"}:
            continue
        if line.startswith("论坛 ›") or line.startswith("BT综合区 ›"):
            continue
        if line.startswith("› "):
            line = line[2:].strip()
        if normalized_title and line == normalized_title:
            continue
        if line in seen:
            continue
        seen.add(line)
        lines.append(line)
    return "\n".join(lines).strip()


def _detail_desc_candidates(raw: dict[str, Any], nested: dict[str, Any]) -> list[tuple[str, str]]:
    candidates: list[tuple[str, str]] = []
    for key in ("summary", "desc", "description", "content", "excerpt"):
        for source in (raw, nested):
            value = source.get(key)
            if isinstance(value, str) and value.strip():
                candidates.append((key, value))
    return candidates


def _detail_desc(row: dict[str, Any]) -> str:
    if not isinstance(row, dict):
        return ""
    raw = _poster_raw(row)
    nested = _poster_nested_raw(row)
    title = _poster_title(row)
    for key, value in _detail_desc_candidates(raw, nested):
        text = _clean_desc_text(value, title=title)
        if not text:
            continue
        if key == "content":
            return text.splitlines()[0].strip() or text
        return text
    return ""


def _needs_poster_detail_backfill(row: dict[str, Any], poster: dict[str, Any]) -> bool:
    source = str((row or {}).get("source") or "").strip().lower()
    if not row.get("id"):
        return False
    if not poster.get("title") or not poster.get("link"):
        return True
    return source in {"x1080x", "t66y"} and not poster.get("desc")


def _apply_detail_backfill(poster: dict[str, Any], row: dict[str, Any], raw: Any) -> None:
    filled = {**row, "raw": raw}
    title, link, desc = _poster_title(filled), _poster_link(filled), _detail_desc(filled)
    if title:
        poster["title"] = title
    if link:
        poster["link"] = link
    if desc:
        poster["desc"] = desc
    poster["tags"] = _extract_tags(poster["title"])


async def _posters_with_detail_backfill(request: Request, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """列表行不带 raw；缺标题 / 链接、或 x1080x / t66y 缺简介的行从 article_meta.raw 补。整页一次查完：
    原来逐行调文章详情（还会算候选评分、读第三方资料，真实库一行约 80 ms，一页 18 行就多 1.4 秒）。
    补的字段和原来一样只来自文章列与 raw；查不到时保留列表里的值。"""
    posters = [_to_poster(row) for row in rows]
    pending = [str(row.get("id")) for row, poster in zip(rows, posters, strict=True) if _needs_poster_detail_backfill(row, poster)]
    if not pending:
        return posters
    ok, data, _error = _unwrap_uc(await _uc(request).poster_raw_meta(item_ids=pending))
    raw_by_id = data if ok and isinstance(data, dict) else {}
    for row, poster in zip(rows, posters, strict=True):
        raw = raw_by_id.get(str(row.get("id")))
        if raw is not None:
            _apply_detail_backfill(poster, row, raw)
    return posters


# ---------------------------------------------------------------------------
# Tasks helpers (plan -> task)
# ---------------------------------------------------------------------------

_RE_HOURLY = re.compile(r"^\s*0\s+\*\s+\*\s+\*\s+\*\s*$")
_RE_DAILY = re.compile(r"^\s*0\s+\d{1,2}\s+\*\s+\*\s+\*\s*$")
_RE_WEEKLY = re.compile(r"^\s*0\s+\d{1,2}\s+\*\s+\*\s+[0-7]\s*$")


def _cron_to_freq(cron_enabled: bool, cron_expr: str) -> str:
    if not cron_enabled:
        return "manual"
    expr = (cron_expr or "").strip()
    if not expr:
        return "manual"
    if _RE_HOURLY.match(expr):
        return "hourly"
    if _RE_WEEKLY.match(expr):
        return "weekly"
    if _RE_DAILY.match(expr):
        return "daily"
    return "cron"


def _freq_to_cron(freq: str) -> tuple[bool, str]:
    f = (freq or "").strip().lower()
    if f == "hourly":
        return True, "0 * * * *"
    if f == "daily":
        return True, "0 3 * * *"
    if f == "weekly":
        return True, "0 3 * * 1"
    return False, "0 3 * * *"


def _flatten_sections(plan: dict[str, Any]) -> list[str]:
    sources = plan.get("sources") or []
    sections = plan.get("sections") or {}
    if not isinstance(sections, dict):
        return []
    source_order = list(sources) or list(sections.keys())
    seen: set[str] = set()
    out: list[str] = []
    for source in source_order:
        for section in sections.get(source) or []:
            if section and section not in seen:
                seen.add(section)
                out.append(section)
    return out


def _to_task(plan: dict[str, Any], runs: list[dict[str, Any]] | None) -> dict[str, Any]:
    runs = runs or []
    enabled = parse_bool_flag(plan.get("enabled", True), default=True)
    cron_enabled = parse_bool_flag(plan.get("cron_enabled"), default=False)
    page_limit = _safe_int(plan.get("page_limit") or 9, default=9)
    view = build_task_run_view(enabled=enabled, runs=runs)
    return {
        "id": str(plan.get("id") or ""),
        "name": str(plan.get("name") or ""),
        "enabled": enabled,
        "sources": list(plan.get("sources") or []),
        "sections": _flatten_sections(plan),
        "sections_by_source": dict(plan.get("sections") or {}) if isinstance(plan.get("sections"), dict) else {},
        "keywords": _store_norm_keywords(plan.get("keywords")),
        "page_limit": page_limit,
        "freq": _cron_to_freq(cron_enabled, str(plan.get("cron_expr") or "")),
        "lastRun": view.last_run_ms,
        "lastCount": view.last_count,
        "lastOk": view.last_ok,
        "runStatus": view.run_status,
        "healthStatus": view.health_status,
        "spark": view.spark,
    }


def _payload_to_plan(body: dict[str, Any], *, include_keywords: bool = True) -> dict[str, Any]:
    from crawler.config import load_crawler_config

    raw_sources = body.get("sources") or []
    sources = raw_sources if isinstance(raw_sources, list) else []
    sections_map: dict[str, list[str]] = {}
    raw_sections_by_source = body.get("sections_by_source")
    if isinstance(raw_sections_by_source, dict):
        for source, sections in raw_sections_by_source.items():
            if str(source or "").strip() and isinstance(sections, list):
                sections_map[str(source).strip()] = [str(s).strip() for s in sections if str(s).strip()]
    else:
        sections_arr = body.get("sections") or []
        if sources and isinstance(sections_arr, list):
            sections_map[str(sources[0])] = [str(s).strip() for s in sections_arr if str(s).strip()]
    cron_enabled, cron_expr = _freq_to_cron(str(body.get("freq") or "manual"))
    meta = build_sources_meta_from_config(load_crawler_config())
    payload: dict[str, Any] = {
        "name": str(body.get("name") or "").strip() or "未命名计划",
        "enabled": parse_bool_flag(body.get("enabled", True), default=True),
        "sources": list(sources),
        "sections": sections_map,
        "discover_mode": "stop_tid",
        "page_limit": clamp_page_limit_for_sources(body.get("page_limit"), list(sources), meta),
        "cron_enabled": cron_enabled,
        "cron_expr": cron_expr,
    }
    if include_keywords:
        payload["keywords"] = _store_norm_keywords(body.get("keywords"))
    return payload


# ---------------------------------------------------------------------------
# Posters endpoints
# ---------------------------------------------------------------------------


def _normalize_poster_status(status: str) -> str:
    """UI 状态 → 后端状态：new→undelivered，其余按原词透传（未知则空）。"""

    return {"delivered": "delivered", "queued": "queued", "failed": "failed", "new": "undelivered"}.get((status or "").strip().lower(), "")


async def _posters_page_response(request: Request, resp: dict[str, Any] | None, *, offset: int, limit: int) -> dict[str, Any]:
    """UC ``items`` 响应 → 海报墙分页 envelope ``{items, total, offset, limit}``。"""

    if not isinstance(resp, dict) or resp.get("ok") is False:
        _ok, _data, error = _unwrap_uc(resp)
        return {"success": False, "data": None, "error": error}
    data = resp.get("data")
    meta = resp.get("meta") if isinstance(resp.get("meta"), dict) else {}
    rows = (data or {}).get("rows") if isinstance(data, dict) else (data if isinstance(data, list) else [])
    posters = await _posters_with_detail_backfill(request, [dict(row or {}) for row in (rows or [])])
    return ok_envelope({"items": posters, "total": int(meta.get("total") or 0), "offset": int(offset or 0), "limit": int(limit or 25)})


@router.get("/posters")
async def list_posters(
    request: Request,
    limit: int = 25,
    offset: int = 0,
    q: str = "",
    source: str = "",
    section: str = "",
    status: str = "",
    emby: str = "",
    range: str = "all",
    sort: str = "newest",
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    """海报列表：服务端分页。data 形状 ``{items, total, offset, limit}``。

    total 为“当前筛选条件下的全库命中数”，供前端计算总页数并翻页。所有筛选
    （q/section/status/emby/range）均走服务端，翻页只请求对应 offset 的一页。
    """

    resp = await _uc(request).items(
        limit=limit,
        offset=offset,
        q=q,
        source=source,
        section=section,
        status=_normalize_poster_status(status),
        emby=emby,
        range=range,
        sort=sort,
    )
    return await _posters_page_response(request, resp, offset=offset, limit=limit)


@router.get("/posters/sections")
async def list_poster_sections(
    request: Request,
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    """海报墙板块筛选项：全库 DISTINCT section（section 为空时用 category；动态，非配置硬编码）。

    前端据此列出板块，选中后带 ``section`` 参数走服务端过滤。/posters 不再顺带算这一项。
    """

    ok, data, error = _unwrap_uc(await _uc(request).poster_sections())
    if not ok:
        return {"success": False, "data": None, "error": error}
    sections = [str(name).strip() for name in (data or []) if str(name or "").strip()]
    return ok_envelope(sections)


@router.post("/posters/refresh")
async def refresh_posters(
    request: Request,
    limit: int = 25,
    offset: int = 0,
    q: str = "",
    source: str = "",
    section: str = "",
    status: str = "",
    emby: str = "",
    range: str = "all",
    sort: str = "newest",
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    """与 ``GET /posters`` 同语义，纯重新拉取当前筛选的一页（data 形状一致）。"""

    resp = await _uc(request).items(
        limit=limit,
        offset=offset,
        q=q,
        source=source,
        section=section,
        status=_normalize_poster_status(status),
        emby=emby,
        range=range,
        sort=sort,
    )
    return await _posters_page_response(request, resp, offset=offset, limit=limit)


def _directory_cid_from_defaults(defaults: dict[str, Any]) -> int | None:
    raw_text = str(defaults.get("directory_cid_115")).strip()
    return int(raw_text) if raw_text.isdigit() else None


def _resolve_default_deliver_target() -> DeliveryTarget | None:
    """Resolve the effective default delivery target for auto delivery."""

    try:
        from services.crawler.admin_runtime_snapshot import build_ui_config

        config = dict(build_ui_config() or {})
    except Exception:
        config = {}

    defaults = dict(config.get("deliver_defaults") or {})
    # Fresh installs read provider enablement/path only; legacy 115 paths are never guessed as CIDs.
    if not defaults and not config.get("deliver_115") and not config.get("deliver_cd2"):
        try:
            from crawler.config import load_crawler_config

            runtime_cfg = load_crawler_config()
            d115_enabled = parse_bool_flag(getattr(runtime_cfg, "deliver_115_enabled", False), default=False)
            cd2_enabled = parse_bool_flag(getattr(runtime_cfg, "deliver_cd2_enabled", False), default=False)
            cd2_path = str(getattr(runtime_cfg, "deliver_cd2_save_path", "") or "").strip() or None
            if not d115_enabled and cd2_enabled:
                return DeliveryTarget(provider="cd2", save_path=cd2_path)
            if d115_enabled:
                return DeliveryTarget(provider="115", directory_cid=None)
            if cd2_enabled:
                return DeliveryTarget(provider="cd2", save_path=cd2_path)
        except (AttributeError, OSError, RuntimeError, TypeError, ValueError):
            return None

    target = resolve_default_provider(config)
    if target == "115":
        return DeliveryTarget(provider="115", directory_cid=_directory_cid_from_defaults(defaults))
    if target == "cd2":
        deliver_cd2 = dict(config.get("deliver_cd2") or {})
        cd2_path = str(deliver_cd2.get("save_path") or defaults.get("save_path_cd2") or defaults.get("default_save_path") or "").strip()
        return DeliveryTarget(provider="cd2", save_path=cd2_path or None)
    return None


@router.post("/posters/deliver")
async def deliver_poster(
    request: Request,
    body: dict[str, Any] = _DELIVER_BODY,
    id: int = Query(..., description="article tid"),
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    """投递海报：新客户端显式传 provider；旧客户端由 BFF 注入默认 target。"""

    request_body = dict(body or {})
    request_body["mode"] = str(request_body.get("mode") or "auto").strip() or "auto"
    if not str(request_body.get("provider") or request_body.get("deliver_to") or "").strip():
        target = _resolve_default_deliver_target()
        if target is None:
            return err_envelope("INVALID_DELIVERY_TARGET", "unknown_delivery_target")
        request_body.update(target.to_payload())
    resp = await _uc(request).deliver_item(
        item_id=int(id),
        body=request_body,
    )
    ok, data, error = _unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}
    result = data if isinstance(data, dict) else {}
    queued = bool(result.get("queued", True))
    provider = str(result.get("provider") or result.get("deliver_to") or request_body.get("provider") or request_body.get("deliver_to") or "").strip()
    # 将幂等状态提升到 BFF 顶层。旧版只保留 result，前端因此把
    # ``already=true,status=success,queued=false`` 误判成投递失败。
    return ok_envelope(
        {
            "id": id,
            "deliver_to": provider,
            "provider": provider,
            "queued": queued,
            "already": bool(result.get("already", False)),
            "requeued": bool(result.get("requeued", False)),
            "task_id": str(result.get("task_id") or ""),
            "status": str(result.get("status") or ""),
            "mode": str(result.get("mode") or request_body.get("mode") or ""),
            "requested_article_id": str(result.get("requested_article_id") or id),
            "selected_article_id": str(result.get("selected_article_id") or ""),
            "target": result.get("target"),
            "result": result,
        }
    )


@router.get("/posters/{item_id}")
async def poster_detail(
    request: Request,
    item_id: int,
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    resp = await _uc(request).item_detail(item_id=item_id)
    ok, data, error = _unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}

    row = dict(data or {})
    title = _poster_title(row)
    return ok_envelope(
        {
            "id": row.get("id"),
            "tid": row.get("tid"),
            "title": title,
            "source": row.get("source") or "",
            "section": row.get("section") or "",
            "cover": f"/admin/crawler/api/posters/{row.get('id')}/cover" if row.get("id") else "",
            "link": _poster_link(row),
            "status": _normalize_status(row.get("status")),
            "ts": _to_ms_ts(row.get("created_at")),
            "desc": _detail_desc(row),
            "tags": _extract_tags(title),
            "previewUrls": preview_proxy_urls(item_id, row.get("preview_urls")),
            "number": str(row.get("number") or ""),
            "emby": _to_bool_flag(row.get("emby")),
            "rank": _rank_to_bff(row.get("rank")),
            "externalMeta": _external_meta_to_bff(row.get("external_meta"), item_id=item_id, number=str(row.get("number") or "")),
        }
    )


def _external_meta_fetcher_for(provider: str):
    return get_external_metadata_fetcher(provider)


def _external_metadata_config_from_runtime() -> Any:
    try:
        return external_metadata_config_from_storage(build_ui_config(), known_providers=registered_provider_names())
    except Exception:
        return external_metadata_config_from_storage({}, known_providers=registered_provider_names())


async def _crawler_pool_for_request(request: Request) -> Any:
    pool = getattr(request.app.state, "crawler_db_pool", None)
    if pool is not None:
        return pool
    return await ensure_pool(getattr(request.app, "state", None))


@router.post("/posters/{item_id}/external-meta/refresh")
async def refresh_poster_external_meta(
    request: Request,
    item_id: int,
    provider: str | None = Query(None),
    force: bool = Query(True),
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    resp = await _uc(request).item_detail(item_id=item_id)
    ok, data, error = _unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}
    row = dict(data or {})
    number = str(row.get("number") or "").strip()
    if not number:
        return err_envelope("MISSING_NUMBER", "missing_number")

    pool = await _crawler_pool_for_request(request)
    config = _external_metadata_config_from_runtime()
    requested_provider = str(provider).strip().lower() if provider is not None and str(provider).strip() else None
    ctx = ProviderChainContext(
        number=number,
        title=str(row.get("title") or ""),
        source=str(row.get("source") or ""),
        section=str(row.get("section") or ""),
        tags=tuple(str(item) for item in row.get("tags") or []) if isinstance(row.get("tags"), list | tuple) else (),
    )
    providers = (requested_provider,) if requested_provider else chain_for_context(ctx, config)
    provider_fetchers = {}
    for provider_name in providers:
        try:
            provider_fetchers[provider_name] = _external_meta_fetcher_for(provider_name)
        except ExternalMetadataProviderError:
            continue
    meta = await refresh_with_fallback(
        pool,
        ctx,
        config,
        requested_provider=requested_provider,
        force=force,
        rate_limiter=_EXTERNAL_METADATA_RATE_LIMITER,
        provider_fetchers=provider_fetchers,
    )
    return ok_envelope({"externalMeta": _external_meta_to_bff(meta, item_id=item_id, number=number)})


@router.get("/posters/{item_id}/cover")
async def poster_cover(
    request: Request,
    item_id: str,
    _user: str = Depends(get_admin_user),
):
    from crawler.cover_cache import cover_cache_control, mime_for_path

    path = await _uc(request).cover(item_id=item_id)
    return FileResponse(path, media_type=mime_for_path(path), headers={"Cache-Control": cover_cache_control(path)})


# ---------------------------------------------------------------------------
# Tasks endpoints
# ---------------------------------------------------------------------------


async def _gather_tasks(request: Request) -> tuple[bool, list[dict[str, Any]] | None, dict[str, Any]]:
    plans_resp = await _uc(request).list_plans()
    ok, plans_data, error = _unwrap_uc(plans_resp)
    if not ok:
        return False, None, error
    plans = list((plans_data or {}).get("plans") or [])

    out: list[dict[str, Any]] = []
    uc = _uc(request)
    for plan in plans:
        plan_id = str(plan.get("id") or "")
        runs: list[dict[str, Any]] = []
        if plan_id:
            try:
                runs_resp = await uc.list_runs(plan_id=plan_id, limit=7, offset=0)
                ok_r, runs_data, _ = _unwrap_uc(runs_resp)
                if ok_r and isinstance(runs_data, dict):
                    raw_runs = runs_data.get("runs") or []
                    if isinstance(raw_runs, list):
                        runs = raw_runs
            except Exception:
                runs = []
        out.append(_to_task(plan, runs))
    return True, out, {}


@router.get("/tasks")
async def list_tasks(
    request: Request,
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    ok, tasks, error = await _gather_tasks(request)
    if not ok:
        return {"success": False, "data": None, "error": error}
    return ok_envelope(tasks or [])


async def _task_by_plan_id(request: Request, plan_id: str) -> dict[str, Any]:
    plans_resp = await _uc(request).list_plans()
    _, plans_data, _ = _unwrap_uc(plans_resp)
    plans = list((plans_data or {}).get("plans") or [])
    plan = next((p for p in plans if str(p.get("id") or "") == plan_id), {})
    if not plan:
        return {}
    try:
        runs_resp = await _uc(request).list_runs(plan_id=plan_id, limit=7, offset=0)
        _, runs_data, _ = _unwrap_uc(runs_resp)
        runs = list((runs_data or {}).get("runs") or [])
    except Exception:
        runs = []
    return _to_task(plan, runs)


@router.post("/tasks/upsert")
async def upsert_task(
    request: Request,
    body: dict[str, Any] = _TASK_UPSERT_BODY,
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    plan_id = str(body.get("id") or "").strip()
    plan_body = _payload_to_plan(body, include_keywords="keywords" in body)
    if plan_id:
        resp = await _uc(request).update_plan(plan_id, plan_body)
    else:
        resp = await _uc(request).create_plan(plan_body)
    ok, data, error = _unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}
    plan = (data or {}).get("plan") or {}
    new_id = plan_id or str(plan.get("id") or "")
    if new_id:
        return ok_envelope(await _task_by_plan_id(request, new_id))
    return ok_envelope(_to_task(plan, []))


@router.post("/tasks/remove")
async def remove_task(
    request: Request,
    id: str = Query(...),
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    resp = await _uc(request).delete_plan(id)
    ok, _, error = _unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}
    return ok_envelope({"id": id})


@router.post("/tasks/toggle")
async def toggle_task(
    request: Request,
    id: str = Query(...),
    enabled: bool = Query(...),
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    resp = await _uc(request).update_plan(id, {"enabled": bool(enabled)})
    ok, _, error = _unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}
    return ok_envelope(await _task_by_plan_id(request, id))


@router.post("/tasks/run")
async def run_task(
    request: Request,
    id: str = Query(...),
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    resp = await _uc(request).run_plan_once(plan_id=id)
    ok, data, error = _unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}
    task = await _task_by_plan_id(request, id)
    # 这一轮可能还没跑完（run_status=running：剩下的作业在后台 worker 手里，workers_active=False 时没人接着跑），前端据此不报「完成」
    run = data if isinstance(data, dict) else {}
    tail = {"run_status": str(run.get("run_status") or ""), "workers_active": bool(run.get("workers_active"))}
    return ok_envelope({"task": task, "got": int(task.get("lastCount") or 0), **tail})


# ---------------------------------------------------------------------------
# Dashboard / stats
# ---------------------------------------------------------------------------

_VALID_RANGES = {"day", "week", "month"}


@router.get("/task-dash")
async def task_dashboard(
    request: Request,
    range: str = "day",
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    rng = (range or "day").strip().lower()
    if rng not in _VALID_RANGES:
        rng = "day"
    resp = await _uc(request).task_dashboard(range=rng)
    ok, data, error = _unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}
    payload = dict(data or {})
    payload.setdefault("live_run", None)
    return ok_envelope(payload)


# Import 相关路由已抽到 routes_crawler_import_api.py（保持本文件在模块化行数红线内）。


_UI_TO_DB_SOURCE = {
    "sht": "sehuatang",
    "t66y": "t66y",
    "x1080x": "x1080x",
}


@router.get("/stats/section-stock")
async def section_stock(
    request: Request,
    source: str = "sht",
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    s = (source or "sht").strip().lower()
    if s == "all":
        db_source = ""
    else:
        db_source = _UI_TO_DB_SOURCE.get(s, s)
    resp = await _uc(request).home_json(range="all", source=db_source)
    ok, data, error = _unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}
    sections = (data or {}).get("sections") or []
    return ok_envelope(
        [{"name": str(item.get("name") or ""), "value": int(item.get("count") or item.get("value") or 0)} for item in sections if isinstance(item, dict)]
    )


def _settings_from_config(data: dict[str, Any]) -> dict[str, Any]:
    config = dict(data or {})
    deliver_115 = dict(config.get("deliver_115") or {})
    deliver_cd2 = dict(config.get("deliver_cd2") or {})
    deliver = dict(config.get("deliver") or {})
    defaults = dict(config.get("deliver_defaults") or {})

    target = resolve_default_provider(config)
    if target is None:
        target = str(defaults.get("target") or defaults.get("default_target") or "").strip().lower()
        if target not in {"115", "cd2"}:
            target = ""
        if not target and parse_bool_flag(deliver_cd2.get("enabled"), default=False) and not parse_bool_flag(deliver_115.get("enabled"), default=False):
            target = "cd2"
        if not target:
            target = "115"
    directory_cid = _directory_cid_from_defaults(defaults)
    directory_label = str(defaults.get("directory_label_115") or "").strip()

    external_metadata = external_metadata_config_from_storage(config, known_providers=registered_provider_names())
    return {
        "defaults": {
            "target": target,
            "directory_cid_115": directory_cid,
            "directory_label_115": directory_label,
        },
        "notify_enabled": parse_bool_flag(deliver.get("notify_enabled", True), default=True),
        "deliver_115_enabled": parse_bool_flag(deliver_115.get("enabled", False), default=False),
        "deliver_cd2_enabled": parse_bool_flag(deliver_cd2.get("enabled", False), default=False),
        "deliver_cd2_configured": bool(str(deliver_cd2.get("save_path") or "").strip()),
        "externalMetadata": external_metadata_config_to_api(external_metadata),
        "searchProviders": search_providers_from_storage(config),
    }


@router.get("/meta")
async def crawler_meta(
    request: Request,
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    resp = await _uc(request).meta()
    ok, data, error = _unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}
    payload = dict(data or {})
    payload["sections_by_source"] = dict(payload.get("sections_by_source") or {})
    return ok_envelope(payload)


@router.get("/settings")
async def settings_get(
    request: Request,
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    resp = await _uc(request).config_get()
    ok, data, error = _unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}
    return ok_envelope(_settings_from_config(dict(data or {})))


@router.post("/settings")
async def settings_update(
    request: Request,
    body: dict[str, Any] = _SETTINGS_BODY,
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    patch: dict[str, Any] = {}
    if "notify_enabled" in body:
        patch["deliver"] = {"notify_enabled": parse_bool_flag(body.get("notify_enabled", True), default=True)}
    if any(key in body for key in {"target", "directory_cid_115", "directory_label_115"}):
        target = str(body.get("target") or "115").strip().lower()
        raw_cid = body.get("directory_cid_115")
        if raw_cid in (None, ""):
            directory_cid: int | None = None
        else:
            try:
                directory_cid = int(str(raw_cid).strip())
            except (TypeError, ValueError, OverflowError):
                return err_envelope("INVALID_DIRECTORY_CID", "directory_cid_must_be_non_negative")
            if directory_cid < 0:
                return err_envelope("INVALID_DIRECTORY_CID", "directory_cid_must_be_non_negative")
        patch["deliver_defaults"] = {
            "target": target,
            "directory_cid_115": directory_cid,
            "directory_label_115": str(body.get("directory_label_115") or "").strip(),
        }
    if "externalMetadata" in body:
        external_metadata = external_metadata_config_from_api(body.get("externalMetadata"), known_providers=registered_provider_names())
        patch["external_metadata"] = external_metadata_config_to_storage(external_metadata)
    if "searchProviders" in body:
        providers, had_invalid = normalize_search_providers(body.get("searchProviders"))
        if had_invalid:
            return err_envelope("INVALID_SEARCH_PROVIDERS", "invalid_search_providers")
        patch["external_search"] = search_providers_to_storage(providers)
    resp = await _uc(request).config_update(patch=patch)
    ok, data, error = _unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}
    return ok_envelope(_settings_from_config(dict(data or {})))


@router.post("/settings/test-cd2")
async def settings_test_cd2(
    request: Request,
    body: dict[str, Any] = _SETTINGS_BODY,
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    resp = await _uc(request).test_cd2(cfg=dict(body or {}))
    ok, data, error = _unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}
    return ok_envelope(data or {})
