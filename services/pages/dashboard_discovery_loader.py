from __future__ import annotations

import asyncio
from typing import Any

from services.pages.view_models import (
    HOMEPAGE_PROVIDER_TIMEOUT_SEC,
    FeaturedPickVM,
    UpcomingItemVM,
    _fetch_bangumi_calendar,
    _fetch_douban_trending,
    _fetch_imdb_trending,
    _normalize_title,
    _safe_await,
)


async def _load_provider_data(*, app: Any) -> dict[str, dict[str, Any]]:
    try:
        if app is None:
            return {}
        core_ctx = getattr(app.state, "ctx", None)
        tmdb = getattr(core_ctx, "tmdb_gateway", None) if core_ctx is not None else getattr(app.state, "tmdb_gateway", None)
        http = getattr(core_ctx, "http_client", None) if core_ctx is not None else getattr(app.state, "http_client", None)
    except Exception:
        tmdb = None
        http = None

    tasks: dict[str, Any] = {}
    if tmdb is not None:
        tasks["tmdb_trending"] = _safe_await(tmdb.get_json("/trending/tv/day"), timeout_sec=HOMEPAGE_PROVIDER_TIMEOUT_SEC, default={})
        tasks["tmdb_airing_today"] = _safe_await(tmdb.get_json("/tv/airing_today"), timeout_sec=HOMEPAGE_PROVIDER_TIMEOUT_SEC, default={})
        tasks["tmdb_on_the_air"] = _safe_await(tmdb.get_json("/tv/on_the_air"), timeout_sec=HOMEPAGE_PROVIDER_TIMEOUT_SEC, default={})
    if http is not None:
        tasks["douban_trending"] = _safe_await(_fetch_douban_trending(http), timeout_sec=HOMEPAGE_PROVIDER_TIMEOUT_SEC, default={})
        tasks["imdb_trending"] = _safe_await(_fetch_imdb_trending(http), timeout_sec=HOMEPAGE_PROVIDER_TIMEOUT_SEC, default={})
        tasks["bangumi_calendar"] = _safe_await(_fetch_bangumi_calendar(http), timeout_sec=HOMEPAGE_PROVIDER_TIMEOUT_SEC, default={})
    if not tasks:
        return {}
    keys = list(tasks.keys())
    values = await asyncio.gather(*[tasks[key] for key in keys], return_exceptions=True)
    return {key: value if isinstance(value, dict) else {} for key, value in zip(keys, values, strict=False)}


def _pick_provider(provider_data: dict[str, dict[str, Any]], *names: str) -> list[dict[str, Any]]:
    for name in names:
        rows = (provider_data.get(name) or {}).get("results") or []
        if isinstance(rows, list) and rows:
            return [row for row in rows if isinstance(row, dict)]
    return []


async def load_dashboard_discovery_context(*, app: Any, recent_context_task: Any) -> dict[str, Any]:
    recent_context = await recent_context_task
    recent_items = list((recent_context or {}).get("recent_items") or [])
    provider_data = await _load_provider_data(app=app)

    featured_name = ""
    featured_desc = ""
    results = _pick_provider(provider_data, "tmdb_trending", "douban_trending", "imdb_trending", "bangumi_calendar")
    if results:
        result0 = results[0] or {}
        featured_name = _normalize_title(result0)
        featured_desc = str(result0.get("overview") or "").strip()
    if not featured_name:
        for item in recent_items:
            featured_name = (getattr(item, "display_title", None) or getattr(item, "text", None) or "").strip()
            if featured_name:
                break
    if not featured_desc:
        featured_desc = "根据你的入库与热榜动态，自动挑选当前最值得一看的内容。"

    upcoming: list[UpcomingItemVM] = []
    for row in _pick_provider(provider_data, "tmdb_airing_today", "bangumi_calendar")[:2]:
        name = _normalize_title(row)
        if name:
            upcoming.append(UpcomingItemVM(name=name, time_label="今日", is_today=True))
    for row in _pick_provider(provider_data, "tmdb_on_the_air", "douban_trending", "imdb_trending", "bangumi_calendar"):
        if len(upcoming) >= 3:
            break
        name = _normalize_title(row)
        if name and all(item.name != name for item in upcoming):
            upcoming.append(UpcomingItemVM(name=name, time_label="本周", is_today=False))
    if not upcoming:
        for item in recent_items[:3]:
            title = (getattr(item, "display_title", None) or getattr(item, "text", None) or "").strip()
            if title:
                upcoming.append(UpcomingItemVM(name=title, time_label="近期", is_today=False))
    while len(upcoming) < 3:
        upcoming.append(UpcomingItemVM(name="--", time_label="--", is_today=False))

    return {
        "featured_pick": FeaturedPickVM(name=featured_name or "--", desc=featured_desc),
        "upcoming_items": upcoming[:3],
    }
