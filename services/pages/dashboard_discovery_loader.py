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


def _recent_title(item: Any) -> str:
    return (getattr(item, "display_title", None) or getattr(item, "text", None) or "").strip()


def _featured_from_providers(provider_data: dict[str, dict[str, Any]]) -> tuple[str, str]:
    results = _pick_provider(provider_data, "tmdb_trending", "douban_trending", "imdb_trending", "bangumi_calendar")
    if not results:
        return "", ""
    result0 = results[0] or {}
    return _normalize_title(result0), str(result0.get("overview") or "").strip()


def _featured_name_from_recent(recent_items: list[Any]) -> str:
    for item in recent_items:
        title = _recent_title(item)
        if title:
            return title
    return ""


def _dashboard_featured_pick(
    provider_data: dict[str, dict[str, Any]],
    recent_items: list[Any],
) -> FeaturedPickVM:
    name, desc = _featured_from_providers(provider_data)
    if not name:
        name = _featured_name_from_recent(recent_items)
    if not desc:
        desc = "根据你的入库与热榜动态，自动挑选当前最值得一看的内容。"
    return FeaturedPickVM(name=name or "--", desc=desc)


def _append_upcoming_from_rows(
    upcoming: list[UpcomingItemVM],
    rows: list[dict[str, Any]],
    *,
    time_label: str,
    is_today: bool,
    limit: int,
) -> None:
    for row in rows:
        if len(upcoming) >= limit:
            break
        name = _normalize_title(row)
        if name and all(item.name != name for item in upcoming):
            upcoming.append(UpcomingItemVM(name=name, time_label=time_label, is_today=is_today))


def _append_recent_upcoming(upcoming: list[UpcomingItemVM], recent_items: list[Any], *, limit: int) -> None:
    for item in recent_items[:limit]:
        title = _recent_title(item)
        if title:
            upcoming.append(UpcomingItemVM(name=title, time_label="近期", is_today=False))


def _pad_upcoming(upcoming: list[UpcomingItemVM], *, limit: int) -> list[UpcomingItemVM]:
    while len(upcoming) < limit:
        upcoming.append(UpcomingItemVM(name="--", time_label="--", is_today=False))
    return upcoming[:limit]


def _dashboard_upcoming_items(
    provider_data: dict[str, dict[str, Any]],
    recent_items: list[Any],
) -> list[UpcomingItemVM]:
    upcoming: list[UpcomingItemVM] = []
    _append_upcoming_from_rows(
        upcoming,
        _pick_provider(provider_data, "tmdb_airing_today", "bangumi_calendar")[:2],
        time_label="今日",
        is_today=True,
        limit=3,
    )
    _append_upcoming_from_rows(
        upcoming,
        _pick_provider(provider_data, "tmdb_on_the_air", "douban_trending", "imdb_trending", "bangumi_calendar"),
        time_label="本周",
        is_today=False,
        limit=3,
    )
    if not upcoming:
        _append_recent_upcoming(upcoming, recent_items, limit=3)
    return _pad_upcoming(upcoming, limit=3)


async def load_dashboard_discovery_context(*, app: Any, recent_context_task: Any) -> dict[str, Any]:
    recent_context = await recent_context_task
    recent_items = list((recent_context or {}).get("recent_items") or [])
    provider_data = await _load_provider_data(app=app)

    return {
        "featured_pick": _dashboard_featured_pick(provider_data, recent_items),
        "upcoming_items": _dashboard_upcoming_items(provider_data, recent_items),
    }
