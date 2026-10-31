"""入库监控的媒体库基线：事件到来时按判重键去 Emby 查同一部片子 / 同一集现有的版本。

每个事件最多一次 GET /Items，结果条数有上限，带超时；不扫全库、不在启动时预热。
服务端过滤参数只是缩小范围的提示，是不是同一部片子 / 同一集在本地用和事件相同的
:func:`event_identity` 再判一次，服务端忽略了某个参数也只会少判、不会误判。

返回值约定：
- ``None``：查不了（Emby 未配置 / 请求失败 / 结果里连新文件自己都没有，说明这次结果不可信），
  调用方退回进程内记住的已知文件；
- 列表：Emby 当前记录的这部片子 / 这一集的全部文件版本（包含新文件自己）。
"""

from __future__ import annotations

import os
from typing import Any, Mapping, Optional

from core.logging import get_biz_logger
from ports.settings_provider import get_settings
from services.dedup.models import MediaFile
from services.dedup.services.ingest_event_identity import EventIdentity, event_identity, path_key

biz = get_biz_logger(__name__)

LOOKUP_TIMEOUT_SECONDS = 10.0
MOVIE_LOOKUP_LIMIT = 50
EPISODE_LOOKUP_LIMIT = 50
_FIELDS = "Path,MediaSources,ProviderIds"


async def lookup_emby_versions(identity: EventIdentity, new_file: MediaFile) -> Optional[list[MediaFile]]:
    params = _query_params(identity)
    if params is None:
        return None
    settings = get_settings()
    base = str(getattr(settings, "EMBY_BASE_URL", "") or "").strip().rstrip("/")
    api_key = str(getattr(settings, "EMBY_API_KEY", "") or "").strip()
    if not base or not api_key:
        return None

    try:
        from core.http import get_http_client

        http = await get_http_client()
        resp = await http.get(f"{base}/Items", params={**params, "api_key": api_key}, timeout=LOOKUP_TIMEOUT_SECONDS)
        status = int(resp.status_code)
        payload = resp.json() if status < 400 else None
    except Exception as exc:
        _warn_lookup_failed(type(exc).__name__)
        return None
    if status >= 400:
        _warn_lookup_failed(f"HTTP {status}")
        return None

    versions = _matching_versions(payload, identity)
    if versions is None:
        _warn_lookup_failed("响应格式不对")
        return None
    if not any(path_key(version.path) == path_key(new_file.path) for version in versions):
        # Emby 刚推了这个文件的入库事件，查回来却没有它：多半是服务端没认过滤参数，这次结果不当基线。
        return None
    return versions


def _query_params(identity: EventIdentity) -> Optional[dict[str, Any]]:
    if identity.kind == "movie" and identity.tmdb_id:
        return {
            "Recursive": "true",
            "IncludeItemTypes": "Movie,Video",
            "AnyProviderIdEquals": f"tmdb.{identity.tmdb_id}",
            "Fields": _FIELDS,
            "Limit": MOVIE_LOOKUP_LIMIT,
        }
    if identity.kind == "episode" and identity.series_id:
        return {
            "ParentId": identity.series_id,
            "Recursive": "true",
            "IncludeItemTypes": "Episode",
            "ParentIndexNumber": identity.season,
            "MinIndexNumber": identity.episode,
            "SortBy": "IndexNumber",
            "SortOrder": "Ascending",
            "Fields": _FIELDS,
            "Limit": EPISODE_LOOKUP_LIMIT,
        }
    return None


def _matching_versions(payload: Any, identity: EventIdentity) -> Optional[list[MediaFile]]:
    items = payload.get("Items") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        return None
    versions: list[MediaFile] = []
    for item in items:
        if not isinstance(item, dict):
            continue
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
                size=_size(source.get("Size") if source.get("Size") is not None else item.get("Size")),
                media_id=media_key,
                data_source="emby",
            )
        )
    return files


def _size(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    try:
        return max(int(value), 0)
    except (TypeError, ValueError):
        return 0


def _warn_lookup_failed(cause: str) -> None:
    biz.warn(
        "⚠️ 入库监控查询 Emby 现有版本失败：本条入库事件改用进程内记住的已知文件比对，可能漏判。建议：检查 Emby 地址、API Key 与网络连通性。",
        原因=cause,
        reason="ingest_monitor_emby_lookup_failed",
    )
