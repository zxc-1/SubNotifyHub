"""入库监控查 Emby 的两件事：按条目 ID 回查事件里缺的字段；按判重键查同一部片子 / 同一集现有的版本。

都走现有的 HTTP 客户端和 Emby 配置，每个请求都有硬超时（连同读响应体）；不扫全库、不在启动时预热。

媒体库基线不依赖服务端认不认过滤参数：
- 电影先按 TMDB ID（AnyProviderIdEquals）查；结果里没有新文件、或结果被截断（服务端没认过滤），
  再按片名（SearchTerm）查一次；
- 剧集按 /Shows/{SeriesId}/Episodes?Season=N 分页查这一季；
- 查回来的每个条目都在本地用和事件相同的 :func:`event_identity` 再核对一次（电影比 TMDB ID，
  剧集比剧集 Id + 季集号），对不上的丢掉。服务端忽略了某个参数只会少判，不会误判。

基线返回值约定：
- ``None``：查不了（Emby 未配置 / 请求失败或超时 / 结果不全 / 结果里连新文件自己都没有，
  说明这次结果不可信），调用方退回进程内记住的已知文件；
- 列表：Emby 当前记录的这部片子 / 这一集的全部文件版本（包含新文件自己）。
"""

from __future__ import annotations

import asyncio
import os
from typing import Any, Iterator, Mapping, Optional
from urllib.parse import quote

import httpx

from core.logging import get_biz_logger
from ports.settings_provider import get_settings
from services.dedup.models import MediaFile
from services.dedup.services.ingest_event_identity import EventIdentity, event_identity, media_size, path_key

biz = get_biz_logger(__name__)

# 单个请求的硬超时；基线查询可能翻几页，整次另有总时长上限，不让一个事件一直占着判重锁。
LOOKUP_TIMEOUT_SECONDS = 10.0
LOOKUP_BUDGET_SECONDS = 30.0
MOVIE_LOOKUP_LIMIT = 50
# 一季最多查 EPISODE_PAGE_SIZE * EPISODE_MAX_PAGES 集（500）；改动时同步 _warn_season_incomplete 的文案。
EPISODE_PAGE_SIZE = 100
EPISODE_MAX_PAGES = 5
_FIELDS = "Path,MediaSources,ProviderIds"

# 查询失败的原因（写进日志字段）。
NOT_CONFIGURED = "未配置 Emby 地址或 API Key"
ITEM_NOT_FOUND = "Emby 里查不到这个条目"
_TIMEOUT = "请求超时"
_BAD_RESPONSE = "响应格式不对"
_PAGE_CAP = "这一季超过分页上限"
_PAGING_IGNORED = "服务端不认分页参数"

# 请求 Emby 时预期会出现的失败：传输层 / 地址非法 / 系统网络错误 / 客户端已关闭 / 响应体不是 JSON。
_TRANSPORT_ERRORS = (httpx.HTTPError, httpx.InvalidURL, OSError, RuntimeError, ValueError)

_Connection = tuple[str, str]


def _emby_connection() -> Optional[_Connection]:
    settings = get_settings()
    base = str(getattr(settings, "EMBY_BASE_URL", "") or "").strip().rstrip("/")
    api_key = str(getattr(settings, "EMBY_API_KEY", "") or "").strip()
    return (base, api_key) if base and api_key else None


async def _emby_get(conn: _Connection, path: str, params: Mapping[str, Any]) -> tuple[Any, Optional[str]]:
    """GET 一次 Emby；返回 (JSON, None) 或 (None, 失败原因)。"""
    base, api_key = conn
    try:
        from core.http import get_http_client

        http = await get_http_client()
        request = http.get(f"{base}{path}", params={**params, "api_key": api_key}, timeout=LOOKUP_TIMEOUT_SECONDS)
        resp = await asyncio.wait_for(request, timeout=LOOKUP_TIMEOUT_SECONDS)
        status = int(resp.status_code)
        if status >= 400:
            return None, f"HTTP {status}"
        return resp.json(), None
    except (TimeoutError, httpx.TimeoutException):
        return None, _TIMEOUT
    except _TRANSPORT_ERRORS as exc:
        return None, type(exc).__name__


async def fetch_emby_item(item_id: str) -> tuple[Optional[dict[str, Any]], Optional[str]]:
    """按条目 ID 回查 Emby：路径、各版本大小、ProviderIds、剧集 Id 与季集号。

    一个事件只发这一个请求（带硬超时）。返回 (条目, None) 或 (None, 失败原因)。
    """
    conn = _emby_connection()
    if conn is None:
        return None, NOT_CONFIGURED
    payload, cause = await _emby_get(conn, "/Items", {"Ids": item_id, "Fields": _FIELDS})
    if cause is not None:
        return None, cause
    items = _payload_items(payload)
    if items is None:
        return None, _BAD_RESPONSE
    for item in items:
        if str(item.get("Id") or "") == item_id:
            return item, None
    return None, ITEM_NOT_FOUND


async def lookup_emby_versions(identity: EventIdentity, new_file: MediaFile) -> Optional[list[MediaFile]]:
    if not _can_query(identity):
        return None
    conn = _emby_connection()
    if conn is None:
        return None
    try:
        return await asyncio.wait_for(_lookup_versions(conn, identity, new_file), timeout=LOOKUP_BUDGET_SECONDS)
    except Exception as exc:
        # 基线查不了只影响这一条入库事件改用已知文件比对，不能让入库监控整条事件失败。
        _warn_lookup_failed(_TIMEOUT if isinstance(exc, TimeoutError) else type(exc).__name__)
        return None


def _can_query(identity: EventIdentity) -> bool:
    if identity.kind == "movie":
        return bool(identity.tmdb_id)
    return bool(identity.series_id) and identity.season is not None and identity.episode is not None


async def _lookup_versions(conn: _Connection, identity: EventIdentity, new_file: MediaFile) -> Optional[list[MediaFile]]:
    if identity.kind == "movie":
        return await _movie_versions(conn, identity, new_file)
    return await _episode_versions(conn, identity, new_file)


async def _movie_versions(conn: _Connection, identity: EventIdentity, new_file: MediaFile) -> Optional[list[MediaFile]]:
    for params in _movie_queries(identity, new_file):
        payload, cause = await _emby_get(conn, "/Items", params)
        if cause is not None:
            _warn_lookup_failed(cause)
            return None
        versions = _matching_versions(payload, identity)
        if versions is None:
            _warn_lookup_failed(_BAD_RESPONSE)
            return None
        # Emby 刚推了这个文件的入库事件：结果里没有它，或结果被截断（服务端多半没认过滤参数），都不当基线。
        if _contains(versions, new_file) and _is_complete_page(payload):
            return versions
    return None


def _movie_queries(identity: EventIdentity, new_file: MediaFile) -> Iterator[dict[str, Any]]:
    base = {"Recursive": "true", "IncludeItemTypes": "Movie,Video", "Fields": _FIELDS, "Limit": MOVIE_LOOKUP_LIMIT}
    yield {**base, "AnyProviderIdEquals": f"tmdb.{identity.tmdb_id}"}
    title = _search_title(new_file)
    if title:
        yield {**base, "SearchTerm": title}


def _search_title(file: MediaFile) -> Optional[str]:
    # 只用刮削出的片名；名字就是文件名本身（没刮削出片名）时按名字搜不到，不发这个请求。
    title = str(file.name or "").strip()
    if not title or title == os.path.basename(str(file.path or "")):
        return None
    return title


def _is_complete_page(payload: Any) -> bool:
    items = _payload_items(payload) or []
    total = _total_count(payload)
    return total is None or total <= len(items)


def _contains(versions: list[MediaFile], file: MediaFile) -> bool:
    key = path_key(file.path)
    return any(path_key(version.path) == key for version in versions)


async def _episode_versions(conn: _Connection, identity: EventIdentity, new_file: MediaFile) -> Optional[list[MediaFile]]:
    items, cause = await _season_items(conn, identity)
    if items is None:
        if cause in (_PAGE_CAP, _PAGING_IGNORED):
            _warn_season_incomplete(cause)
        else:
            _warn_lookup_failed(cause or _BAD_RESPONSE)
        return None
    versions = _verified_versions(items, identity)
    return versions if _contains(versions, new_file) else None


async def _season_items(conn: _Connection, identity: EventIdentity) -> tuple[Optional[list[dict[str, Any]]], Optional[str]]:
    """分页取这一季的全部单集；服务端不认 Season 过滤时多拿到的别季单集由客户端核对丢掉。"""
    path = f"/Shows/{quote(str(identity.series_id), safe='')}/Episodes"
    collected: list[dict[str, Any]] = []
    seen: set[str] = set()
    for page in range(EPISODE_MAX_PAGES):
        params = {"Season": identity.season, "Fields": _FIELDS, "StartIndex": page * EPISODE_PAGE_SIZE, "Limit": EPISODE_PAGE_SIZE}
        payload, cause = await _emby_get(conn, path, params)
        if cause is not None:
            return None, cause
        items = _payload_items(payload)
        if items is None:
            return None, _BAD_RESPONSE
        fresh = [item for item in items if _item_key(item) not in seen]
        if items and not fresh:
            # 整页都是见过的条目：服务端没认 StartIndex，再翻也只会重复。
            return None, _PAGING_IGNORED
        collected.extend(fresh)
        seen.update(_item_key(item) for item in fresh)
        if len(items) != EPISODE_PAGE_SIZE or _reached_total(payload, len(collected)):
            return collected, None
    return None, _PAGE_CAP


def _item_key(item: Mapping[str, Any]) -> str:
    return str(item.get("Id") or item.get("Path") or id(item))


def _reached_total(payload: Any, collected: int) -> bool:
    total = _total_count(payload)
    return total is not None and collected >= total


def _payload_items(payload: Any) -> Optional[list[dict[str, Any]]]:
    items = payload.get("Items") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        return None
    return [item for item in items if isinstance(item, dict)]


def _total_count(payload: Any) -> Optional[int]:
    total = payload.get("TotalRecordCount") if isinstance(payload, dict) else None
    if isinstance(total, bool) or not isinstance(total, int):
        return None
    return total


def _matching_versions(payload: Any, identity: EventIdentity) -> Optional[list[MediaFile]]:
    items = _payload_items(payload)
    return None if items is None else _verified_versions(items, identity)


def _verified_versions(items: list[dict[str, Any]], identity: EventIdentity) -> list[MediaFile]:
    """只留和事件同一部片子 / 同一集的条目（判重键与事件相同）。"""
    versions: list[MediaFile] = []
    for item in items:
        found = event_identity({"Item": item})
        if found is None or found.kind != identity.kind or found.media_key != identity.media_key:
            continue
        versions.extend(_item_files(item, identity.media_key))
    return versions


def _item_files(item: Mapping[str, Any], media_key: Optional[str]) -> list[MediaFile]:
    """一个 Emby 条目可能合并了多个版本（多个 MediaSource），每个版本算一个文件。"""
    item_id = str(item.get("Id") or "")
    sources = [source for source in (item.get("MediaSources") or []) if isinstance(source, dict)]
    if not sources:
        sources = [{"Id": item_id, "Path": item.get("Path"), "Size": item.get("Size")}]
    files: list[MediaFile] = []
    for source in sources:
        path = str(source.get("Path") or item.get("Path") or "").strip()
        if not path:
            continue
        files.append(
            MediaFile(
                file_id=str(source.get("Id") or item_id or path),
                path=path,
                name=str(item.get("Name") or os.path.basename(path)),
                size=media_size(source.get("Size") if source.get("Size") is not None else item.get("Size")),
                media_id=media_key,
                data_source="emby",
            )
        )
    return files


def _warn_lookup_failed(cause: str) -> None:
    biz.warn(
        "⚠️ 入库监控查询 Emby 现有版本失败：本条入库事件改用进程内记住的已知文件比对，可能漏判。建议：检查 Emby 地址、API Key 与网络连通性。",
        原因=cause,
        reason="ingest_monitor_emby_lookup_failed",
    )


def _warn_season_incomplete(cause: str) -> None:
    biz.warn(
        "⚠️ 入库监控没查全这一季的单集：本条入库事件改用进程内记住的已知文件比对，可能漏判。"
        "建议：一季超过 500 集（绝对集数编排的长篇动画）属已知限制，可忽略；否则检查 Emby 版本或反向代理是否改写了分页参数。",
        原因=cause,
        reason="ingest_monitor_emby_season_incomplete",
    )
