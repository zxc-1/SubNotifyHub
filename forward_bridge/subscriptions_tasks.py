"""Forward-Bridge: subscription task orchestration."""

from __future__ import annotations

from typing import Any, Dict

from core.logging import get_biz_logger

from .models import ForwardSubscribePayload
from .notify_ctx import reset_notify_ctx, set_notify_ctx
from .subscription_workflow import build_default_subscription_workflow
from .subscriptions_core import (
    SUB_CACHE,
    mh_delete_subscription,
    mh_update_subscription_seasons,
    parse_selected_seasons,
    refresh_sub_cache,
)

biz = get_biz_logger(__name__)


def _build_notify_context(payload: ForwardSubscribePayload) -> dict[str, Any]:
    media_type = str(getattr(payload, "type", None) or "").strip().lower()
    if media_type not in {"movie", "tv"}:
        media_type = "tv" if getattr(payload, "season", None) is not None else "movie"
    return {
        "year": getattr(payload, "year", None),
        "source_tag": getattr(payload, "source_tag", None),
        "source_label": getattr(payload, "source_label", None),
        "source_value": getattr(payload, "source_value", None),
        "media_type": media_type,
    }


async def create_mediahelp_sub_task(
    p: ForwardSubscribePayload,
) -> tuple[bool, str]:
    with biz.entry(
        domain="转发桥",
        action="订阅任务",
        group_title="MediaHelp 订阅任务",
        title_name=getattr(p, "name", None),
        tmdb_id=getattr(p, "tmdbid", None),
        year=getattr(p, "year", None),
        season=getattr(p, "season", None),
    ):
        biz.step("▶️ 开始：准备创建或更新 MediaHelp 订阅任务。无需操作。", i=1, total=5)
        ok, detail = await _create_mediahelp_sub_task_impl(p)

        if ok:
            biz.set_result(
                "ok",
                "完成（含提示/跳过：多为正常去重或缓存策略，详见上方 ⚠️ 记录）",
                建议="如频繁出现同类提示，请检查 MediaHelp 连通性、订阅缓存刷新锁竞争与上游重复请求。",
            )
        else:
            biz.set_result(
                "fail",
                "失败（订阅未创建或未更新，详见上方 ❌/⚠️ 记录）",
                失败原因=(detail or "")[:200],
            )

        return ok, detail


async def _create_mediahelp_sub_task_impl(
    p: ForwardSubscribePayload,
) -> tuple[bool, str]:
    biz.detail(
        "ℹ️ 创建订阅任务：开始创建/更新 MediaHelp 订阅任务。无需操作。",
        stage="mediahelp_sub_create",
        name=getattr(p, "name", None),
        tmdbid=getattr(p, "tmdbid", None),
        year=getattr(p, "year", None),
        season=getattr(p, "season", None),
    )
    token = set_notify_ctx({k: v for k, v in _build_notify_context(p).items() if v is not None and str(v).strip()})
    try:
        workflow = build_default_subscription_workflow()
        return await workflow.ensure_subscription(p)
    finally:
        reset_notify_ctx(token)


async def unsubscribe_with_season(tmdb_id: int, season: int) -> Dict[str, Any]:
    await refresh_sub_cache()
    entry = SUB_CACHE.get(tmdb_id)
    if not entry:
        return {"ok": False, "detail": "subscription cache entry missing; refresh required before season unsubscribe"}
    selected = entry.get("selected_seasons") or []
    is_all_seasons, selected_seasons = parse_selected_seasons(selected)

    if not is_all_seasons and selected_seasons:
        new_seasons = [s for s in selected_seasons if s != season]
        if new_seasons:
            ok, detail = await mh_update_subscription_seasons(tmdb_id, [int(s) for s in new_seasons])
            if not ok:
                return {"ok": False, "detail": detail}
            return {"ok": True, "message": "updated_seasons"}

        ok, detail = await mh_delete_subscription(tmdb_id, trigger_season=season)
        if not ok:
            return {"ok": False, "detail": detail}
        return {"ok": True, "message": "deleted_all_seasons"}

    ok, detail = await mh_delete_subscription(tmdb_id, trigger_season=season)
    if not ok:
        return {"ok": False, "detail": detail}
    return {"ok": True, "message": "deleted_full_subscription"}
