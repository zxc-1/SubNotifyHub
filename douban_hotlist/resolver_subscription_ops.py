from __future__ import annotations

from typing import Optional, Tuple

from application.usecases.subscription_entrypoints import native_selected
from core.logging import get_biz_logger

from . import automation
from .flow_types import HotlistResolveContext

biz = get_biz_logger("douban_hotlist.resolver")


async def ensure_auto_subscription(
    *,
    tmdb_id: int,
    media_type: str,
    name: str = "",
    year: Optional[int] = None,
    season: Optional[int] = None,
    source_tag: Optional[str] = None,
    source_label: Optional[str] = None,
    source_value: Optional[str] = None,
) -> Tuple[bool, str]:
    """Create a MediaHelp subscription task (best-effort)."""
    try:
        from forward_bridge.subscription_api import ensure_mediahelp_subscription

        media = str(media_type or "").lower().strip()
        if media not in ("movie", "tv"):
            media = ""
        season_no = season if type(season) is int and season >= 0 else None
        decision = await automation.admission(tmdb_id=int(tmdb_id), media_type=media) if media else None
        if decision is not None:
            return decision
        if native_selected():
            from .subscription_executor import ensure_native

            if not media:
                return False, "media_type_unresolved"
            return await ensure_native(tmdb_id=int(tmdb_id), media_type=media, title=name, season=season_no)

        biz.detail(
            "▶️ 发起 MediaHelp 订阅请求",
            stage="douban_mediahelp_subscribe",
            tmdb_id=int(tmdb_id),
            media_type=(media if media else None),
            name=str(name or "")[:60] or None,
            year=(int(year) if isinstance(year, int) else None),
            season=season_no,
        )

        ok, detail = await ensure_mediahelp_subscription(
            tmdbid=int(tmdb_id),
            type=(media if media else None),
            name=(str(name or "") or None),
            year=(int(year) if isinstance(year, int) else None),
            season=season_no,
            source_tag=source_tag,
            source_label=source_label,
            source_value=source_value,
        )
        message = str(detail or "").strip()
        if len(message) > 120:
            message = message[:120] + "…"
        return bool(ok), message
    except Exception as e:
        biz.fail(
            "创建 MediaHelp 订阅失败：订阅请求抛出异常，已返回失败结果。建议：检查 MEDIAHELP_BASE/TOKEN、网络连通性，并查看错误详情定位问题。",
            exc=e,
            tmdb_id=tmdb_id,
            media_type=media_type,
            error=str(e)[:120],
        )
        message = str(getattr(e, "message", "") or str(e) or "").strip()
        if message:
            if len(message) > 120:
                message = message[:120] + "…"
            return False, f"exception:{message}"
        return False, "exception"


def resolve_subscription_year(ctx: HotlistResolveContext, *, year_hint: Optional[int]) -> Optional[int]:
    if isinstance(year_hint, int):
        return year_hint
    tmdb_year = (ctx.tmdb or {}).get("year")
    return tmdb_year if isinstance(tmdb_year, int) else None
