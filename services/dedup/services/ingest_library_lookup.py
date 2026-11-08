"""入库监控查 Emby 的两件事：按条目 ID 回查事件里缺的字段；按判重键查同一部片子 / 同一集现有的版本。

都走现有的 HTTP 客户端和 Emby 配置，每个请求都有硬超时（连同读响应体）；不扫全库、不在启动时预热。

Emby 停机 / 连不上时熔断：连续 :data:`BREAKER_THRESHOLD` 次超时、传输失败或 5xx 后，
:data:`BREAKER_COOLDOWN_SECONDS` 秒内不再请求 Emby（直接返回 :data:`BREAKER_OPEN`），到点后只放一个请求试探，
成功就恢复，失败再暂停一轮。整季导入时不会每条事件都等满超时、一直占着判重锁；回查失败的事件照常排退避重查。
4xx 说明 Emby 本身在正常响应（配置或条目的问题），不计入。

媒体库基线不依赖服务端认不认过滤参数：
- 电影先按 TMDB ID（AnyProviderIdEquals）查；结果里没有新文件、或结果被截断（服务端没认过滤），
  再按片名（SearchTerm）查一次；没有 TMDB ID、只有番号的电影按番号（SearchTerm）查；
- 剧集按 /Shows/{SeriesId}/Episodes?Season=N 查这一季：服务端不认按集号过滤（Emby 4.9.3 实测 MinIndexNumber /
  IndexNumber 都被忽略），但列表按集号排序，先按集号算出位置只取附近一段；这一段两头夹住了目标集号、排序单调时
  就够了，否则退回整季分页；同一部剧放在别的媒体库里时 Emby 另建了一个剧集条目，
  按剧集的 TMDB / TVDB ID（AnyProviderIdEquals）找出这些条目（本地核对 ID 和季集编排方式，最多 3 个），
  各查同一季，只留同季同集的；找出的剧集按剧集 Id 缓存 10 分钟，整季导入时不每集重复查；
- 查回来的每个条目都在本地用和事件相同的 :func:`event_identity` 再核对一次（电影比 TMDB ID，
  剧集比剧集 Id + 季集号；只有番号的电影比片名 / 文件名 / 所在目录名里的番号），对不上的丢掉。服务端忽略了某个参数只会少判，不会误判。

基线返回值约定：
- ``None``：查不了（Emby 未配置 / 请求失败或超时 / 结果不全 / 结果里连新文件自己都没有，
  说明这次结果不可信），调用方退回进程内记住的已知文件；
- 列表：Emby 当前记录的这部片子 / 这一集的全部文件版本（包含新文件自己）。
"""

from __future__ import annotations

import asyncio
import os
import time
from dataclasses import replace
from typing import Any, Iterator, Mapping, Optional
from urllib.parse import quote

import httpx

from core.logging import get_biz_logger
from ports.settings_provider import get_settings
from services.dedup.models import MediaFile
from services.dedup.services.ingest_event_identity import (
    EventIdentity,
    code_key,
    event_identity,
    media_code,
    media_size,
    non_negative_int,
    path_key,
    source_path,
)

biz = get_biz_logger(__name__)

# 单个请求的硬超时；基线查询可能翻几页，整次另有总时长上限，不让一个事件一直占着判重锁。
LOOKUP_TIMEOUT_SECONDS = 10.0
LOOKUP_BUDGET_SECONDS = 30.0
MOVIE_LOOKUP_LIMIT = 50
# 一季最多查 EPISODE_PAGE_SIZE * EPISODE_MAX_PAGES 集（500）；改动时同步 _warn_season_incomplete 的文案。
EPISODE_PAGE_SIZE = 100
EPISODE_MAX_PAGES = 5
# 按集号取一段：从「集号 - 1 - EPISODE_WINDOW_BEFORE」这个位置取 EPISODE_WINDOW_SIZE 条。真实库里位置和集号的偏差
# 来自缺集、续接编号、同一集多个条目（2026-11-08 抽查 109 季最大 24），一段夹不住时退回整季分页。
EPISODE_WINDOW_BEFORE = 100
EPISODE_WINDOW_SIZE = 200
_FIELDS = "Path,MediaSources,ProviderIds"
_SERIES_FIELDS = "ProviderIds,DisplayOrder"
# 别的媒体库里的同一部剧：最多比几个、按剧集 Id 缓存多久；按这些 ID 认同一部剧（依次取第一个有的）。
SIBLING_SERIES_LIMIT = 3
SIBLING_SERIES_CACHE_SECONDS = 600.0
_SERIES_PROVIDERS = ("Tmdb", "Tvdb")
_SIBLING_CACHE_MAX = 1000

# 查询失败的原因（写进日志字段）。
NOT_CONFIGURED = "未配置 Emby 地址或 API Key"
ITEM_NOT_FOUND = "Emby 里查不到这个条目"
_TIMEOUT = "请求超时"
_BAD_RESPONSE = "响应格式不对"
_PAGE_CAP = "这一季超过分页上限"
_PAGING_IGNORED = "服务端不认分页参数"
_SERIES_SEARCH_TRUNCATED = "按 ID 找剧集的结果被截断（服务端多半没认过滤参数）"
BREAKER_OPEN = "Emby 连续请求失败，暂停查询中"

# 连续这么多次 Emby 请求超时 / 连不上 / 5xx 后暂停查询，暂停多久后放一个请求试探。
BREAKER_THRESHOLD = 3
BREAKER_COOLDOWN_SECONDS = 60.0

# 请求 Emby 时预期会出现的失败：传输层 / 地址非法 / 系统网络错误 / 客户端已关闭 / 响应体不是 JSON。
_TRANSPORT_ERRORS = (httpx.HTTPError, httpx.InvalidURL, OSError, RuntimeError, ValueError)

_Connection = tuple[str, str]


def _emby_connection() -> Optional[_Connection]:
    settings = get_settings()
    base = str(getattr(settings, "EMBY_BASE_URL", "") or "").strip().rstrip("/")
    api_key = str(getattr(settings, "EMBY_API_KEY", "") or "").strip()
    return (base, api_key) if base and api_key else None


def _monotonic() -> float:
    return time.monotonic()


class _LookupBreaker:
    """Emby 请求熔断（进程内单例；换了 Emby 地址就重新计数）。"""

    def __init__(self) -> None:
        self.reset()

    def reset(self, base: str = "") -> None:
        self.base = base
        self.failures = 0
        self.open_until: Optional[float] = None
        self.probing = False

    def allow(self, base: str) -> bool:
        if base != self.base:
            self.reset(base)
        if self.open_until is None:
            return True
        if self.probing or _monotonic() < self.open_until:
            return False
        self.probing = True
        return True

    def record(self, emby_down: bool, cause: Optional[str]) -> None:
        self.probing = False
        if not emby_down:
            self.failures = 0
            self.open_until = None
            return
        self.failures += 1
        if self.failures < BREAKER_THRESHOLD:
            return
        # 试探失败时计数早已过阈值：再暂停一轮，但同一次停机只告警一次。
        was_open = self.open_until is not None
        self.open_until = _monotonic() + BREAKER_COOLDOWN_SECONDS
        if not was_open:
            biz.warn(
                "⚠️ Emby 连续请求失败，入库监控暂停查询 Emby：暂停期间入库事件的回查直接按失败处理、排进退避重查，"
                "媒体库基线退回进程内记住的已知文件。建议：检查 Emby 是否在运行、地址和网络是否可达；恢复后自动接着查。",
                连续失败=self.failures,
                最近错误=cause,
                暂停秒数=int(BREAKER_COOLDOWN_SECONDS),
                reason="ingest_monitor_emby_breaker_open",
            )

    def release(self) -> None:
        self.probing = False


_BREAKER = _LookupBreaker()
# (Emby 地址, 剧集 Id) → (过期时间, 别的媒体库里同一部剧的剧集 Id)
_SIBLING_CACHE: dict[tuple[str, str], tuple[float, tuple[str, ...]]] = {}


def reset_lookup_breaker() -> None:
    """清掉熔断状态和剧集跨库缓存（测试 / 改了 Emby 配置后用）。"""
    _BREAKER.reset()
    _SIBLING_CACHE.clear()


async def _emby_get(conn: _Connection, path: str, params: Mapping[str, Any]) -> tuple[Any, Optional[str]]:
    """GET 一次 Emby；返回 (JSON, None) 或 (None, 失败原因)。熔断打开时不发请求，原因是 :data:`BREAKER_OPEN`。"""
    if not _BREAKER.allow(conn[0]):
        return None, BREAKER_OPEN
    try:
        payload, cause, emby_down = await _emby_request(conn, path, params)
    except BaseException:
        # 被取消（总时长上限 / 停服）：这次不算成功也不算失败，只让出试探名额。
        _BREAKER.release()
        raise
    _BREAKER.record(emby_down, cause)
    return payload, cause


async def _emby_request(conn: _Connection, path: str, params: Mapping[str, Any]) -> tuple[Any, Optional[str], bool]:
    """返回 (JSON, 失败原因, Emby 是否像是停机了)。"""
    base, api_key = conn
    try:
        from core.http import get_http_client

        http = await get_http_client()
        request = http.get(f"{base}{path}", params={**params, "api_key": api_key}, timeout=LOOKUP_TIMEOUT_SECONDS)
        resp = await asyncio.wait_for(request, timeout=LOOKUP_TIMEOUT_SECONDS)
        status = int(resp.status_code)
        if status >= 400:
            return None, f"HTTP {status}", status >= 500
        return resp.json(), None, False
    except (TimeoutError, httpx.TimeoutException):
        return None, _TIMEOUT, True
    except _TRANSPORT_ERRORS as exc:
        return None, type(exc).__name__, True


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
        return bool(identity.tmdb_id or identity.media_key)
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
    if not identity.tmdb_id:
        # 只有番号：Emby 按片名模糊搜，结果由 _verified_versions 本地核对番号。
        yield {**base, "SearchTerm": identity.media_key}
        return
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
    items, cause = await _episode_items(conn, identity)
    if items is None:
        if cause in (_PAGE_CAP, _PAGING_IGNORED):
            _warn_season_incomplete(cause)
        else:
            _warn_lookup_failed(cause or _BAD_RESPONSE)
        return None
    versions = _verified_versions(items, identity)
    if not _contains(versions, new_file):
        return None
    return versions + await _sibling_episode_versions(conn, identity)


async def _sibling_episode_versions(conn: _Connection, identity: EventIdentity) -> list[MediaFile]:
    """别的媒体库里同一部剧的同一集；查不了时告警并只比本库（和以前一样），不影响本库的结果。"""
    sibling_ids, cause = await _sibling_series(conn, str(identity.series_id))
    if cause is not None:
        _warn_sibling_lookup_failed(cause)
        return []
    found: list[MediaFile] = []
    for series_id in sibling_ids:
        items, cause = await _episode_items(conn, replace(identity, series_id=series_id))
        if items is None:
            _warn_sibling_lookup_failed(cause or _BAD_RESPONSE)
            return found
        # 两个媒体库指向同一个目录时，新文件自己也会出现在别的库里：路径相同的由调用方排除，不会判成自己的重复。
        found.extend(file for item in items if _same_episode(item, identity, series_id) for file in _item_files(item, identity.media_key))
    return found


def _same_episode(item: Mapping[str, Any], identity: EventIdentity, series_id: str) -> bool:
    found = event_identity({"Item": item})
    return (
        found is not None
        and found.kind == "episode"
        and found.series_id == series_id
        and (found.season, found.episode, found.episode_end) == (identity.season, identity.episode, identity.episode_end)
    )


async def _sibling_series(conn: _Connection, series_id: str) -> tuple[tuple[str, ...], Optional[str]]:
    """别的媒体库里同一部剧的剧集 Id（不含自己）；返回 (剧集 Id, None) 或 ((), 失败原因)。"""
    key = (conn[0], series_id)
    cached = _SIBLING_CACHE.get(key)
    if cached is not None and _monotonic() < cached[0]:
        return cached[1], None
    payload, cause = await _emby_get(conn, "/Items", {"Ids": series_id, "Fields": _SERIES_FIELDS})
    items = None if cause is not None else _payload_items(payload)
    if items is None:
        return (), cause or _BAD_RESPONSE
    series = next((item for item in items if str(item.get("Id") or "") == series_id), None)
    provider = _series_provider(series) if series is not None else None
    siblings: tuple[str, ...] = ()
    if series is not None and provider is not None:
        params = {"Recursive": "true", "IncludeItemTypes": "Series", "Fields": _SERIES_FIELDS, "Limit": MOVIE_LOOKUP_LIMIT}
        payload, cause = await _emby_get(conn, "/Items", {**params, "AnyProviderIdEquals": f"{provider[0].lower()}.{provider[1]}"})
        found = None if cause is not None else _payload_items(payload)
        if found is None:
            return (), cause or _BAD_RESPONSE
        if not _is_complete_page(payload):
            # 查不全就不比；结果照样缓存（记为没有），服务端一直不认过滤时不每集重复查。
            _remember_siblings(key, ())
            return (), _SERIES_SEARCH_TRUNCATED
        siblings = tuple(str(item.get("Id")) for item in found if _same_series(item, series, series_id, provider))[:SIBLING_SERIES_LIMIT]
    _remember_siblings(key, siblings)
    return siblings, None


def _remember_siblings(key: tuple[str, str], siblings: tuple[str, ...]) -> None:
    now = _monotonic()
    if len(_SIBLING_CACHE) >= _SIBLING_CACHE_MAX:
        for stale in [cache_key for cache_key, (expires, _ids) in _SIBLING_CACHE.items() if expires <= now] or list(_SIBLING_CACHE):
            del _SIBLING_CACHE[stale]
    _SIBLING_CACHE[key] = (now + SIBLING_SERIES_CACHE_SECONDS, siblings)


def _series_provider(series: Mapping[str, Any]) -> Optional[tuple[str, str]]:
    provider_ids = _provider_ids(series)
    for name in _SERIES_PROVIDERS:
        value = provider_ids.get(name.lower())
        if value:
            return name, value
    return None


def _provider_ids(item: Mapping[str, Any]) -> dict[str, str]:
    raw = item.get("ProviderIds")
    if not isinstance(raw, dict):
        return {}
    return {str(name).lower(): str(value).strip() for name, value in raw.items() if value is not None and str(value).strip()}


def _same_series(item: Mapping[str, Any], series: Mapping[str, Any], series_id: str, provider: tuple[str, str]) -> bool:
    """是不是同一部剧的另一个剧集条目：ID 相同、季集编排方式相同（不同编排下同一个 S01E01 不是同一集）。"""
    item_id = str(item.get("Id") or "")
    return (
        bool(item_id)
        and item_id != series_id
        and str(item.get("Type") or "").strip().lower() == "series"
        and _provider_ids(item).get(provider[0].lower()) == provider[1]
        and _display_order(item) == _display_order(series)
    )


def _display_order(series: Mapping[str, Any]) -> str:
    # Emby 默认按播出顺序，没写 DisplayOrder 和写了 Aired 是一回事。
    return str(series.get("DisplayOrder") or "").strip().lower() or "aired"


async def _episode_items(conn: _Connection, identity: EventIdentity) -> tuple[Optional[list[dict[str, Any]]], Optional[str]]:
    """这一季里可能和目标集同集号的全部单集：先取目标集号附近一段，证明不了查全时整季分页。"""
    episode = int(identity.episode or 0)
    start = max(0, episode - 1 - EPISODE_WINDOW_BEFORE)
    path = f"/Shows/{quote(str(identity.series_id), safe='')}/Episodes"
    params = {"Season": identity.season, "Fields": _FIELDS, "StartIndex": start, "Limit": EPISODE_WINDOW_SIZE}
    payload, cause = await _emby_get(conn, path, params)
    if cause is not None:
        return None, cause
    items = _payload_items(payload)
    if items is None:
        return None, _BAD_RESPONSE
    if _window_covers(items, start, _total_count(payload), episode):
        return items, None
    return await _season_items(conn, identity)


def _window_covers(items: list[dict[str, Any]], start: int, total: Optional[int], episode: int) -> bool:
    """这一段是否包含了集号等于 ``episode`` 的全部单集：一次拿到了整季；或集号单调不减、两头都越过了目标集号（或到了这一季的头 / 尾）。"""
    if total is not None and len(items) >= total:
        return True
    known = [number for number in (non_negative_int(item.get("IndexNumber")) for item in items) if number is not None]
    if not known or any(left > right for left, right in zip(known, known[1:], strict=False)):
        return False
    reaches_start = start == 0 or known[0] < episode
    reaches_end = known[-1] > episode or (total is not None and start + len(items) >= total)
    return reaches_start and reaches_end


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
        if identity.kind == "movie" and not identity.tmdb_id:
            if _has_code(item, str(identity.media_key)):
                versions.extend(_item_files(item, identity.media_key))
            continue
        found = event_identity({"Item": item})
        if found is None or found.kind != identity.kind or found.media_key != identity.media_key:
            continue
        versions.extend(_item_files(item, identity.media_key))
    return versions


def _has_code(item: Mapping[str, Any], code: str) -> bool:
    """Emby 条目是不是这个番号：看片名、文件名和所在目录名（刮削后片名常常只剩标题）。"""
    if str(item.get("Type") or "").strip().lower() not in ("", "movie", "video"):
        return False
    path = str(item.get("Path") or "").replace("\\", "/")
    parts = path.rstrip("/").split("/")
    candidates = (str(item.get("Name") or ""), parts[-1] if parts else "", parts[-2] if len(parts) > 1 else "")
    wanted = code_key(code)
    return any((found := media_code(text)) is not None and code_key(found) == wanted for text in candidates)


def _item_files(item: Mapping[str, Any], media_key: Optional[str]) -> list[MediaFile]:
    """一个 Emby 条目可能合并了多个版本（多个 MediaSource），每个版本算一个文件。

    .strm 条目的 MediaSource 路径是远程播放地址，换成条目的 .strm 路径（几个版本落到同一个路径时，调用方按路径排除新文件自己，
    不会判成自己的重复）。
    """
    item_id = str(item.get("Id") or "")
    sources = [source for source in (item.get("MediaSources") or []) if isinstance(source, dict)]
    if not sources:
        sources = [{"Id": item_id, "Path": item.get("Path"), "Size": item.get("Size")}]
    files: list[MediaFile] = []
    for source in sources:
        path = source_path(source, item)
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
    if cause == BREAKER_OPEN:
        return  # 熔断打开时已经告警过一次：不再每条事件说一遍
    biz.warn(
        "⚠️ 入库监控查询 Emby 现有版本失败：本条入库事件改用进程内记住的已知文件比对，可能漏判。建议：检查 Emby 地址、API Key 与网络连通性。",
        原因=cause,
        reason="ingest_monitor_emby_lookup_failed",
    )


def _warn_sibling_lookup_failed(cause: str) -> None:
    if cause == BREAKER_OPEN:
        return
    biz.warn(
        "⚠️ 入库监控没查到别的媒体库里的同一部剧：这一集只和本库里的版本比，放在别的库里的同一集可能漏判。"
        "建议：检查 Emby 地址与网络连通性；服务端不认 AnyProviderIdEquals 时属已知限制，可在媒体管理里跑一次重复扫描补上。",
        原因=cause,
        reason="ingest_monitor_emby_sibling_series_failed",
    )


def _warn_season_incomplete(cause: str) -> None:
    biz.warn(
        "⚠️ 入库监控没查全这一季的单集：本条入库事件改用进程内记住的已知文件比对，可能漏判。"
        "建议：一季超过 500 集（绝对集数编排的长篇动画）属已知限制，可忽略；否则检查 Emby 版本或反向代理是否改写了分页参数。",
        原因=cause,
        reason="ingest_monitor_emby_season_incomplete",
    )
