from __future__ import annotations

from datetime import datetime
from typing import Any

from core.time_utils import parse_iso_datetime_utc
from services.pages.view_models import PushLogItemVM, _ago_label, _fill_posters, logger


async def _load_recent_items(*, store: Any) -> list[Any]:
    if store is None:
        return []
    try:
        items = await store.snapshot()
    except Exception:
        return []
    return list(items or [])[:50]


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
            ago = _ago_label(dt) if isinstance(dt, datetime) else "--"
            push.append(PushLogItemVM(text=f"入库：{title}", ago=ago))
        except Exception:
            logger.warn_once(
                "⚠️ 已忽略异常并继续执行：recent push 组装发生异常，已降级继续（不影响主流程）。建议：如频繁出现请检查上游条目对象字段。",
                key="ignored:dashboard_recent_push",
                site="dashboard_recent_loader._build_push_items",
                exc_info=True,
            )
    while len(push) < 3:
        push.append(PushLogItemVM(text="--", ago="--"))
    return push[:3]


async def load_dashboard_recent_context(*, store: Any, recent_total: int) -> dict[str, Any]:
    recent_items = await _load_recent_items(store=store)
    try:
        recent_count = int(recent_total or 0)
    except Exception:
        recent_count = 0
    return {
        "recent_items": recent_items,
        "poster_wall_urls": _build_poster_wall(recent_items),
        "push_items": _build_push_items(recent_items),
        "stats": {"recent_count": recent_count},
    }
