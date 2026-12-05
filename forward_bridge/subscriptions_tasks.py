"""Forward-Bridge: subscription task orchestration."""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Dict

from application.usecases.subscription_entrypoints import native_selected
from core.logging import get_biz_logger

from .models import ForwardSubscribePayload
from .notify_ctx import reset_notify_ctx, set_notify_ctx
from .subscription_workflow import LegacyEnsureReceipt, build_default_subscription_workflow
from .subscriptions_core import (
    SUB_CACHE as SUB_CACHE,
)
from .subscriptions_core import (
    mh_delete_subscription as mh_delete_subscription,
)
from .subscriptions_core import (
    mh_update_subscription_seasons as mh_update_subscription_seasons,
)
from .subscriptions_core import (
    parse_selected_seasons,
)
from .subscriptions_core import (
    refresh_sub_cache as refresh_sub_cache,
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
    if native_selected():
        from domain.media_workflows.errors import MediaWorkflowError

        from .subscription_api import ensure_native_from_payload

        try:
            receipt = await ensure_native_from_payload(p)
        except MediaWorkflowError as exc:
            return False, exc.code
        return True, receipt["subscription_id"]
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


@contextmanager
def _subscription_task_context(p: ForwardSubscribePayload):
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
        yield
    finally:
        reset_notify_ctx(token)


async def _create_mediahelp_sub_task_impl(p: ForwardSubscribePayload) -> tuple[bool, str]:
    with _subscription_task_context(p):
        return await build_default_subscription_workflow().ensure_subscription(p)


async def ensure_legacy_with_receipt(p: ForwardSubscribePayload, *, expected_uuid: str | None = None) -> LegacyEnsureReceipt:
    with _subscription_task_context(p):
        return await build_default_subscription_workflow().ensure_with_receipt(p, expected_uuid=expected_uuid)


async def unsubscribe_with_season(tmdb_id: int, season: int, media_type: str = "") -> Dict[str, Any]:
    from .sub_ops import delete_subscription_locked, resolve_mutation_type, update_seasons_locked
    from .subscription_coordination import subscription_guard
    from .subscription_identity import SubscriptionStateUnavailable
    from .subscription_state_repo import SubscriptionStateRepo

    try:
        kind = await resolve_mutation_type(tmdb_id, media_type)
        async with subscription_guard(kind, tmdb_id):
            entry = await SubscriptionStateRepo().refresh_entry(tmdb_id, kind)
            if not entry:
                return {"ok": False, "detail": "state_unavailable: subscription entry missing"}
            is_all, selected = parse_selected_seasons(entry.get("selected_seasons"))
            remaining = [value for value in selected if value != season]
            if not is_all and remaining:
                ok, detail = await update_seasons_locked(tmdb_id, remaining, media_type=kind, entry=entry)
                message = "updated_seasons"
            else:
                ok, detail = await delete_subscription_locked(tmdb_id, media_type=kind, entry=entry, ctx_notify={"season": season})
                message = "deleted_all_seasons" if not is_all and selected else "deleted_full_subscription"
            return {"ok": ok, "message": message} if ok else {"ok": False, "detail": detail}
    except (SubscriptionStateUnavailable, OSError, ValueError) as exc:
        return {"ok": False, "detail": str(exc)}
