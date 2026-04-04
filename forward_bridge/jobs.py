from __future__ import annotations

from typing import Optional

from .models import ForwardSubscribePayload


def _routes_module():
    from . import routes as routes_module

    return routes_module


async def ensure_sub_job(payload: ForwardSubscribePayload, tmdb_id: int, season: Optional[int]) -> None:
    """Run real subscribe work in background."""
    routes_module = _routes_module()

    key = routes_module._pending_key(tmdb_id, season)
    try:
        ok, detail = await routes_module.ensure_mediahelp_subscription_from_payload(payload)
        if not ok:
            try:
                await routes_module._STATE.clear_pending(key)
            except (ValueError, KeyError, RuntimeError) as e:
                routes_module.biz.warn_once(
                    "⚠️ 非关键异常已忽略：清除 pending 状态失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    key=str(key),
                    原因=type(e).__name__,
                )
            await routes_module.notify_mediahelp(
                "forward_subscribe_failed",
                {"tmdb_id": tmdb_id, "season": season, "detail": detail},
            )
            return

        try:
            routes_module.create_task_logged(
                routes_module.refresh_sub_cache(force=True),
                name="refresh_sub_cache",
                log=routes_module.biz,
            )
        except (RuntimeError, ValueError) as e:
            routes_module.biz.warn_once(
                "⚠️ 非关键异常已忽略：后台刷新订阅缓存任务创建失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                原因=type(e).__name__,
            )
        try:
            await routes_module._STATE.clear_pending(key)
        except (ValueError, KeyError) as e:
            routes_module.biz.warn_once(
                "⚠️ 非关键异常已忽略：清除 pending 状态失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                key=str(key),
                原因=type(e).__name__,
            )
    except Exception as e:
        try:
            await routes_module._STATE.clear_pending(key)
        except (ValueError, KeyError) as e2:
            routes_module.biz.warn_once(
                "⚠️ 非关键异常已忽略：清除 pending 状态失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                key=str(key),
                原因=type(e2).__name__,
            )
        routes_module.biz.fail(
            "❌ Forward 订阅任务崩溃：后台订阅协程发生未捕获异常，已尝试清理 pending 并通知 MediaHelp。建议查看 traceback 并检查 MediaHelp 连通性。",
            exc_info=True,
        )
        try:
            await routes_module.notify_mediahelp(
                "forward_subscribe_failed",
                {"tmdb_id": tmdb_id, "season": season, "detail": str(e)},
            )
        except (ValueError, TypeError, KeyError) as e2:
            routes_module.biz.warn_once(
                "⚠️ 非关键异常已忽略：发送订阅失败通知失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                原因=type(e2).__name__,
            )


async def ensure_unsub_job(tmdb_id: int, season: Optional[int]) -> None:
    """Background unsubscribe for Forward."""
    routes_module = _routes_module()

    key = routes_module._pending_key(tmdb_id, season)
    try:
        if season is not None:
            result = await routes_module.unsubscribe_with_season(int(tmdb_id), int(season))
            ok = bool(result.get("ok"))
            detail = result.get("detail") or result.get("message") or ""
        else:
            ok, detail = await routes_module.mh_delete_subscription(int(tmdb_id))

        if not ok:
            try:
                await routes_module._STATE.clear_pending(key)
            except (ValueError, KeyError) as e:
                routes_module.biz.warn_once(
                    "⚠️ 非关键异常已忽略：清除 pending 状态失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    key=str(key),
                    原因=type(e).__name__,
                )
            await routes_module.notify_mediahelp(
                "forward_unsubscribe_failed",
                {"tmdb_id": tmdb_id, "season": season, "detail": detail},
            )
            return

        try:
            routes_module.create_task_logged(
                routes_module.refresh_sub_cache(force=True),
                name="refresh_sub_cache",
                log=routes_module.biz,
            )
        except (RuntimeError, ValueError) as e:
            routes_module.biz.warn_once(
                "⚠️ 非关键异常已忽略：后台刷新订阅缓存任务创建失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                原因=type(e).__name__,
            )
        try:
            await routes_module._STATE.clear_pending(key)
        except (ValueError, KeyError) as e:
            routes_module.biz.warn_once(
                "⚠️ 非关键异常已忽略：清除 pending 状态失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                key=str(key),
                原因=type(e).__name__,
            )
    except Exception as e:
        try:
            await routes_module._STATE.clear_pending(key)
        except (ValueError, KeyError) as e2:
            routes_module.biz.warn_once(
                "⚠️ 非关键异常已忽略：清除 pending 状态失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                key=str(key),
                原因=type(e2).__name__,
            )
        routes_module.biz.fail(
            "❌ Forward 取消订阅任务崩溃：后台取消订阅协程发生未捕获异常，已尝试清理 pending 并通知 MediaHelp。建议查看 traceback 并检查 MediaHelp 连通性。",
            exc_info=True,
        )
        try:
            await routes_module.notify_mediahelp(
                "forward_unsubscribe_failed",
                {"tmdb_id": tmdb_id, "season": season, "detail": str(e)},
            )
        except (ValueError, TypeError, KeyError) as e2:
            routes_module.biz.warn_once(
                "⚠️ 非关键异常已忽略：发送取消订阅失败通知失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                原因=type(e2).__name__,
            )
