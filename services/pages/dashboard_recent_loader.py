from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from typing import Any

from core.time_utils import parse_iso_datetime_utc
from services.pages.view_models import PushLogItemVM, _ago_label, _fill_posters, logger


async def _load_recent_items(*, store: Any) -> list[Any]:
    if store is None:
        return []
    try:
        loader = getattr(store, "list_for_ui", None)
        items = await loader() if callable(loader) else await store.snapshot()
    except Exception:
        return []
    return list(items or [])[:50]


async def load_emby_recent_items(*, app: Any, cur_settings: Any, limit: int = 12) -> list[Any]:
    """Load browser-safe Emby recent items for dashboard home fallback.

    The lightweight /dashboard/recent API already knows how to normalize Emby
    items and cache poster URLs through /poster_cache, so reuse it here instead
    of duplicating Emby image URL handling.
    """
    try:
        if app is None or cur_settings is None:
            return []
        base = str(getattr(cur_settings, "EMBY_BASE_URL", "") or "").strip()
        api_key = str(getattr(cur_settings, "EMBY_API_KEY", "") or "").strip()
        if not base or not api_key:
            return []
        from services.pages.usecases import PagesUsecase

        request = SimpleNamespace(app=app, state=SimpleNamespace(trace_id="dashboard-home"))
        payload = await PagesUsecase().get_recent_json(request=request, limit=limit)
        if not isinstance(payload, dict) or payload.get("source") != "emby":
            return []
        rows = payload.get("items") or []
        if not isinstance(rows, list):
            return []
        return [SimpleNamespace(**row) for row in rows if isinstance(row, dict)]
    except (AttributeError, TypeError, ValueError, RuntimeError):
        logger.warn_once(
            "⚠️ 已忽略异常并继续执行：dashboard Emby recent 加载失败，已降级继续（不影响主流程）。建议：检查 Emby 配置与海报缓存。",
            key="ignored:dashboard_recent_emby",
            site="dashboard_recent_loader.load_emby_recent_items",
            exc_info=True,
        )
        return []


def _build_poster_wall(recent_items: list[Any]) -> list[str]:
    poster_urls: list[str] = []
    for item in recent_items:
        try:
            poster = (
                getattr(item, "poster_url", None)
                or getattr(item, "web_cover_url", None)
                or getattr(item, "cover_url", None)
                or getattr(item, "backdrop_url", None)
                or getattr(item, "emby_backdrop_url", None)
            )
            if poster:
                poster_urls.append(str(poster))
        except Exception:
            logger.warn_once(
                "⚠️ 已忽略异常并继续执行：recent poster 组装发生异常，已降级继续（不影响主流程）。建议：如频繁出现请检查上游条目对象字段。",
                key="ignored:dashboard_recent_poster",
                site="dashboard_recent_loader._build_poster_wall",
                exc_info=True,
            )
    return _fill_posters(poster_urls, 25)


def _build_push_items(recent_items: list[Any]) -> list[PushLogItemVM]:
    push: list[PushLogItemVM] = []
    for item in recent_items[:10]:
        try:
            title = (getattr(item, "display_title", None) or getattr(item, "text", None) or "").strip()
            if not title:
                continue
            dt = getattr(item, "added_at", None)
            if isinstance(dt, str):
                dt = parse_iso_datetime_utc(dt)
            ago = _ago_label(dt) if isinstance(dt, datetime) else ""
            push.append(PushLogItemVM(text=f"入库：{title}", ago=ago))
        except Exception:
            logger.warn_once(
                "⚠️ 已忽略异常并继续执行：recent push 组装发生异常，已降级继续（不影响主流程）。建议：如频繁出现请检查上游条目对象字段。",
                key="ignored:dashboard_recent_push",
                site="dashboard_recent_loader._build_push_items",
                exc_info=True,
            )
    return push[:3]


async def load_dashboard_recent_context(
    *,
    store: Any,
    recent_total: int,
    app: Any = None,
    cur_settings: Any = None,
    limit: int = 12,
    prefer_emby: bool = True,
) -> dict[str, Any]:
    sent_notifications = await _load_recent_items(store=store)
    recent_items: list[Any] = []
    if prefer_emby:
        recent_items = await load_emby_recent_items(app=app, cur_settings=cur_settings, limit=limit)
    if not recent_items:
        recent_items = sent_notifications
    try:
        recent_count = int(recent_total or 0)
    except Exception:
        recent_count = 0
    if recent_count <= 0:
        recent_count = len(recent_items or [])
    return {
        "recent_items": recent_items,
        "poster_wall_urls": _build_poster_wall(recent_items),
        "push_items": _build_push_items(sent_notifications),
        "stats": {"recent_count": recent_count},
    }
