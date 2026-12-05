"""Ask the integration-configured Emby whether a TMDB title is already in the library."""

from __future__ import annotations

from typing import Any

import httpx

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)
_TYPES = {"movie": "Movie", "tv": "Series"}
_LIMIT = 20


def _matches(item: Any, emby_type: str, tmdb_id: int) -> bool:
    if not isinstance(item, dict) or item.get("Type") != emby_type:
        return False
    providers = item.get("ProviderIds") if isinstance(item.get("ProviderIds"), dict) else {}
    return any(str(key).lower() == "tmdb" and str(value).strip() == str(tmdb_id) for key, value in providers.items())


async def exists(*, media_type: str, tmdb_id: int, settings: Any = None, http: Any = None) -> bool | None:
    """Return True/False when Emby answered conclusively, None when Emby is unconfigured or unreachable."""
    if settings is None:
        from settings.runtime import get_settings

        settings = get_settings()
    base = str(getattr(settings, "EMBY_BASE_URL", "") or "").strip().rstrip("/")
    key = str(getattr(settings, "EMBY_API_KEY", "") or "").strip()
    emby_type = _TYPES.get(media_type)
    if not base or not key or emby_type is None:
        return None
    if http is None:
        from core.http import get_http_client

        http = await get_http_client()
    params = {"Recursive": "true", "IncludeItemTypes": emby_type, "AnyProviderIdEquals": f"tmdb.{int(tmdb_id)}", "Fields": "ProviderIds", "Limit": _LIMIT}
    try:
        response = await http.get(base + "/Items", params=params, headers={"X-Emby-Token": key}, timeout=15, follow_redirects=False)
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        biz.warn("热榜查询 Emby 是否已有条目失败：本轮不建订阅，留待下次重试。建议检查 EMBY_BASE_URL / EMBY_API_KEY 与网络。", 原因=type(exc).__name__)
        return None
    items = payload.get("Items") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        return None
    if any(_matches(item, emby_type, tmdb_id) for item in items):
        return True
    total = payload.get("TotalRecordCount")
    if type(total) is int and total > len(items):
        # Servers that ignore AnyProviderIdEquals return the whole library; keep creating rather than block every title.
        biz.warn_once(
            "热榜按 TMDB ID 查 Emby 时服务端没有过滤：已按库里没有处理，订阅照常创建。建议升级 Emby 或关闭「已在 Emby 就跳过」。",
            key="hotlist_emby_provider_filter_ignored",
        )
    return False


__all__ = ["exists"]
