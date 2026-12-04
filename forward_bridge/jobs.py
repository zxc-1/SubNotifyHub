from __future__ import annotations

from typing import Any, Optional

from application.usecases.subscription_entrypoints import native_selected

from .models import ForwardSubscribePayload
from .notify_ctx import accepted_failure_count
from .subscription_identity import payload_media_type


def _routes_module():
    from . import routes as routes_module

    return routes_module


async def _notify_mediahelp_best_effort(routes_module: Any, event: str, payload: dict[str, Any], *, action: str) -> None:
    try:
        await routes_module.notify_mediahelp(event, payload)
    except (ValueError, TypeError, KeyError, RuntimeError) as e:
        routes_module.biz.warn_once(
            f"⚠️ 非关键异常已忽略：{action}失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            事件=event,
            原因=type(e).__name__,
        )


async def _clear_pending_best_effort(routes_module: Any, key: object) -> None:
    try:
        await routes_module._STATE.clear_pending(key)
    except (ValueError, KeyError, RuntimeError) as e:
        routes_module.biz.warn_once(
            "⚠️ 非关键异常已忽略：清除 pending 状态失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            key=str(key),
            原因=type(e).__name__,
        )


async def ensure_sub_job(payload: ForwardSubscribePayload, tmdb_id: int, season: Optional[int]) -> None:
    """Run real subscribe work in background."""
    if native_selected():
        return
    routes_module = _routes_module()

    key = routes_module._pending_key(tmdb_id, season, payload_media_type(payload))
    failures_before = accepted_failure_count()
    try:
        ok, detail = await routes_module.ensure_mediahelp_subscription_from_payload(payload)
        if not ok:
            await _clear_pending_best_effort(routes_module, key)
            if accepted_failure_count() == failures_before:
                await _notify_mediahelp_best_effort(
                    routes_module,
                    "forward_subscribe_failed",
                    {"tmdb_id": tmdb_id, "season": season, "detail": detail},
                    action="发送订阅失败通知",
                )
            return

        try:
            await routes_module.refresh_sub_cache(force=True)
        except Exception as e:
            routes_module.biz.warn_once(
                "⚠️ 非关键异常已忽略：刷新订阅缓存失败，暂不清除 pending 以避免 Forward 端读取旧缓存。建议检查 MediaHelp 连通性后重试。",
                原因=type(e).__name__,
            )
            return
        await _clear_pending_best_effort(routes_module, key)
    except Exception as e:
        await _clear_pending_best_effort(routes_module, key)
        routes_module.biz.fail(
            "❌ Forward 订阅任务崩溃：后台订阅协程发生未捕获异常，已尝试清理 pending 并通知 MediaHelp。建议查看 traceback 并检查 MediaHelp 连通性。",
            exc_info=True,
        )
        if accepted_failure_count() == failures_before:
            await _notify_mediahelp_best_effort(
                routes_module,
                "forward_subscribe_failed",
                {"tmdb_id": tmdb_id, "season": season, "detail": str(e)},
                action="发送订阅失败通知",
            )


async def ensure_unsub_job(tmdb_id: int, season: Optional[int], media_type: str = "") -> None:
    """Background unsubscribe for Forward."""
    if native_selected():
        return
    routes_module = _routes_module()

    key = routes_module._pending_key(tmdb_id, season, media_type)
    failures_before = accepted_failure_count()
    try:
        if season is not None:
            result = await routes_module.unsubscribe_with_season(int(tmdb_id), int(season), media_type=media_type)
            ok = bool(result.get("ok"))
            detail = result.get("detail") or result.get("message") or ""
        else:
            ok, detail = await routes_module.mh_delete_subscription(int(tmdb_id), media_type=media_type)

        if not ok:
            await _clear_pending_best_effort(routes_module, key)
            if accepted_failure_count() == failures_before:
                await _notify_mediahelp_best_effort(
                    routes_module,
                    "forward_unsubscribe_failed",
                    {"tmdb_id": tmdb_id, "season": season, "detail": detail},
                    action="发送取消订阅失败通知",
                )
            return

        try:
            await routes_module.refresh_sub_cache(force=True)
        except Exception as e:
            routes_module.biz.warn_once(
                "⚠️ 非关键异常已忽略：刷新订阅缓存失败，暂不清除 pending 以避免 Forward 端读取旧缓存。建议检查 MediaHelp 连通性后重试。",
                原因=type(e).__name__,
            )
            return
        await _clear_pending_best_effort(routes_module, key)
    except Exception as e:
        await _clear_pending_best_effort(routes_module, key)
        routes_module.biz.fail(
            "❌ Forward 取消订阅任务崩溃：后台取消订阅协程发生未捕获异常，已尝试清理 pending 并通知 MediaHelp。建议查看 traceback 并检查 MediaHelp 连通性。",
            exc_info=True,
        )
        if accepted_failure_count() == failures_before:
            await _notify_mediahelp_best_effort(
                routes_module,
                "forward_unsubscribe_failed",
                {"tmdb_id": tmdb_id, "season": season, "detail": str(e)},
                action="发送取消订阅失败通知",
            )
