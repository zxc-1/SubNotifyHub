from __future__ import annotations

import asyncio
from dataclasses import asdict
from typing import Any, List, Optional

from core.exceptions import build_degraded_context
from core.logging import get_biz_logger_adapter, get_trace_id
from core.task_registry import create_task_logged
from notifier.dedup import Deduper
from notifier.hooked_notifier import HookedNotifier
from notifier.mediahelp_notify import set_enqueue_func
from notifier.notifier_factory import build_base_notifier, build_notifier
from notifier.worker import NotificationWorker

# Heavy business dependencies live here (services layer), NOT in admin routes.
from ports.settings_provider import get_settings

_logger = get_biz_logger_adapter("emby_notifier.runtime")
_R4A_RUNTIME_EXCEPTION_POLICY = "runtime hot apply=degrade-with-log; task stop cleanup=best-effort"


def _runtime_policy_log_kwargs(
    *,
    key: str,
    site: str,
    reason: str,
    exception_policy: str,
    exc: Exception | None = None,
    exc_info: bool | None = None,
    **extra: object,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "key": key,
        "site": site,
        "reason": reason,
        "exception_policy": exception_policy,
        "degraded": asdict(
            build_degraded_context(
                source=site,
                reason=reason,
                recovered_by="services.runtime.exception_policy",
                impact_scope="runtime_settings",
            )
        ),
        "trace_id": get_trace_id(),
    }
    if exc is not None:
        payload["错误"] = type(exc).__name__
        payload["exc_type"] = type(exc).__name__
        payload["exc_message"] = str(exc)[:200]
        payload["exc_info"] = True if exc_info is None else bool(exc_info)
    elif exc_info is not None:
        payload["exc_info"] = bool(exc_info)
    payload.update({str(k): v for k, v in extra.items() if v is not None})
    return payload


# A conservative list of keys we *actively* apply at runtime after config save.
# Keys outside this set may still take effect if code reads get_settings() each
# time, but we treat them as "restart recommended" for user-facing messaging.
_HOT_APPLY_KEYS = {
    # notifier rebuild
    "NOTIFIER_TYPES",
    "PIPELINE_STEPS",
    "NOTIFIER_TIMEOUT",
    "NOTIFIER_ENQUEUE_TIMEOUT",
    "NOTIFIER_PARALLEL",
    "NOTIFIER_REQUIRE_ALL",
    "NOTIFIER_DRY_RUN",
    "NOTIFIER_MAX_RETRY",
    "NOTIFIER_RETRY_BACKOFF_BASE",
    "NOTIFIER_RETRY_BACKOFF_CAP",
    # worker restart
    "NOTIFIER_MAX_QUEUE_SIZE",
    "NOTIFIER_WORKER_CONCURRENCY",
    # deduper
    "DEDUP_TTL_SECONDS",
    "DEDUP_MAX_SIZE",
    "DEDUP_PERSISTENT",
    # TG polling immediate start/stop
    "TG_BOT_TOKEN",
    "TG_BOT_INBOUND_ENABLED",
    "TG_BOT_MODE",
    "TG_BOT_POLL_OFFSET_PATH",
    "TG_BOT_POLL_DROP_PENDING_UPDATES",
    # forward bridge
    "MEDIAHELP_TOKEN",
    "MEDIAHELP_BASE",
}


def restart_required_keys(changed_keys: List[str]) -> List[str]:
    """Return keys that likely require a process restart.

    This is used by admin UI messaging only.
    """

    out: List[str] = []
    for k in changed_keys or []:
        kk = str(k or "").strip().upper()
        if not kk:
            continue
        if kk in _HOT_APPLY_KEYS:
            continue
        out.append(kk)
    return out


async def stop_task(task: asyncio.Task, *, timeout: float = 5.0, log: Any = None) -> None:
    """Best-effort stop of a background task."""
    log = log or _logger
    try:
        await asyncio.wait_for(task, timeout=timeout)
        return
    except asyncio.TimeoutError:
        pass
    except Exception as e:
        # Task failed quickly; still treat as stopped.
        log.warn_once(
            "停止后台任务：任务提前异常结束（按已停止处理，已忽略）。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
            **_runtime_policy_log_kwargs(
                key="services.runtime.stop_task:task_finished_with_error",
                site="services.runtime.stop_task.wait_for",
                reason="task_finished_with_error",
                exception_policy="best-effort",
                exc=e,
            ),
        )
        return

    try:
        task.cancel()
    except Exception as e:
        log.fail(
            "停止后台任务失败：取消任务时发生异常，可能导致任务残留。建议：查看 traceback 并检查任务实现是否正确响应取消。",
            **_runtime_policy_log_kwargs(
                key="services.runtime.stop_task:task_cancel_failed",
                site="services.runtime.stop_task.cancel",
                reason="task_cancel_failed",
                exception_policy="degrade-with-log",
                exc=e,
            ),
        )
        return

    try:
        await asyncio.wait_for(task, timeout=1.0)
    except Exception as e:
        # Best-effort.
        log.warn_once(
            "停止后台任务：等待取消完成失败（已忽略）。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
            **_runtime_policy_log_kwargs(
                key="services.runtime.stop_task:task_cancel_wait_failed",
                site="services.runtime.stop_task.wait_cancelled",
                reason="task_cancel_wait_failed",
                exception_policy="best-effort",
                exc=e,
            ),
        )


async def apply_tg_polling(app: Any, changed_keys: List[str], *, log: Any = None) -> None:
    """Start/stop Telegram polling mode after settings are saved.

    Root problem we must prevent:
      - Telegram allows only ONE concurrent getUpdates per bot token.
      - This repo has a managed TgPollingService (ServiceManager) AND a legacy
        app.state task starter.
      - If both run, Telegram returns 409 Conflict ("terminated by other getUpdates request").

    Policy:
      - If ServiceManager+TgPollingService exists -> delegate there (single owner).
      - Also stop any legacy app.state.tg_poll_task to avoid duplicates.
      - Only if ServiceManager is not available -> fallback to legacy app.state task.

    This function is best-effort and must never break config save.
    """
    log = log or _logger

    if app is None:
        log.detail("TG 轮询：app 为空，已跳过", trace_id=get_trace_id())
        return

    try:
        s = get_settings()
        desired = (
            bool(getattr(s, "TG_BOT_INBOUND_ENABLED", False))
            and str(getattr(s, "TG_BOT_MODE", "") or "").lower() == "polling"
            and bool(str(getattr(s, "TG_BOT_TOKEN", "") or "").strip())
        )

        # 1) Preferred: managed service (single owner)
        svc_mgr = getattr(app.state, "service_manager", None)
        svc = None
        if svc_mgr is not None:
            try:
                for x in getattr(svc_mgr, "services", []) or []:
                    if getattr(x, "name", "") == "tg_polling":
                        svc = x
                        break
            except Exception as e:
                log.warn_once(
                    "TG 轮询：读取服务管理器失败（已降级到 legacy 轮询检查）。建议：检查 service_manager.services 是否可迭代。",
                    **_runtime_policy_log_kwargs(
                        key="services.runtime.apply_tg_polling:service_manager_probe_failed",
                        site="services.runtime.apply_tg_polling.service_manager",
                        reason="service_manager_probe_failed",
                        exception_policy="degrade-with-log",
                        exc=e,
                    ),
                )
                svc = None

        if svc is not None:
            # Stop any legacy poll task if it exists (avoid duplicate getUpdates).
            legacy_task = getattr(app.state, "tg_poll_task", None)
            legacy_evt = getattr(app.state, "tg_poll_stop", None)
            legacy_running = bool(legacy_task is not None and hasattr(legacy_task, "done") and (not legacy_task.done()))
            if legacy_running:
                log.warn(
                    "⚠️ 检测到重复的 Telegram 轮询任务：将停止旧任务以避免 getUpdates 冲突。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    phase="tg_poll",
                    step="dedup",
                    trace_id=get_trace_id(),
                )
                try:
                    if legacy_evt is not None:
                        legacy_evt.set()
                except Exception as e:
                    log.warn_once(
                        "TG 轮询：设置旧 stop 事件失败（已忽略）。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
                        **_runtime_policy_log_kwargs(
                            key="services.runtime.apply_tg_polling:legacy_stop_event_failed",
                            site="services.runtime.apply_tg_polling.legacy_stop_event",
                            reason="legacy_stop_event_failed",
                            exception_policy="best-effort",
                            exc=e,
                        ),
                    )
                await stop_task(legacy_task, log=log)
                app.state.tg_poll_task = None
                app.state.tg_poll_stop = None

            if desired:
                log.run("▶️ TG 轮询：启动轮询服务", phase="tg_poll", step="service_start", trace_id=get_trace_id())
                await svc.start()
                log.ok("✅ TG 轮询：轮询服务已运行", phase="tg_poll", step="service_start", trace_id=get_trace_id())
            else:
                log.run("▶️ TG 轮询：停止轮询服务", phase="tg_poll", step="service_stop", trace_id=get_trace_id())
                await svc.stop()
                log.ok("✅ TG 轮询：轮询服务已停止", phase="tg_poll", step="service_stop", trace_id=get_trace_id())
            return

        # 2) Fallback: legacy app.state task (api-only deployments)
        task = getattr(app.state, "tg_poll_task", None)
        stop_evt = getattr(app.state, "tg_poll_stop", None)
        running = bool(task is not None and hasattr(task, "done") and (not task.done()))

        restart_keys = {
            "TG_BOT_POLL_OFFSET_PATH",
            "TG_BOT_POLL_DROP_PENDING_UPDATES",
        }
        need_restart = bool(running and any(k in changed_keys for k in restart_keys))

        if not desired:
            if running:
                log.run("▶️ TG 轮询：停止轮询任务", phase="tg_poll", step="stop", trace_id=get_trace_id())
                try:
                    if stop_evt is not None:
                        stop_evt.set()
                except Exception as e:
                    log.warn_once(
                        "TG 轮询：设置 stop 事件失败（已忽略）。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
                        **_runtime_policy_log_kwargs(
                            key="services.runtime.apply_tg_polling:stop_event_failed",
                            site="services.runtime.apply_tg_polling.stop_event",
                            reason="stop_event_failed",
                            exception_policy="best-effort",
                            exc=e,
                        ),
                    )

                await stop_task(task, log=log)
                app.state.tg_poll_task = None
                app.state.tg_poll_stop = None
                log.ok("✅ TG 轮询：轮询任务已停止", phase="tg_poll", step="stop", trace_id=get_trace_id())
            return

        # desired
        if running and not need_restart:
            return

        if running:
            log.run("▶️ TG 轮询：重启轮询任务", phase="tg_poll", step="restart", trace_id=get_trace_id())
            try:
                if stop_evt is not None:
                    stop_evt.set()
            except Exception as e:
                log.warn_once(
                    "TG 轮询：设置 stop 事件失败（已忽略）。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
                    **_runtime_policy_log_kwargs(
                        key="services.runtime.apply_tg_polling:restart_stop_event_failed",
                        site="services.runtime.apply_tg_polling.restart_stop_event",
                        reason="restart_stop_event_failed",
                        exception_policy="best-effort",
                        exc=e,
                    ),
                )
            await stop_task(task, log=log)
        else:
            log.run("▶️ TG 轮询：启动轮询任务", phase="tg_poll", step="start", trace_id=get_trace_id())

        from tg_bot.infra.polling import run_polling  # local import to avoid import-time side effects

        stop_evt = asyncio.Event()
        app.state.tg_poll_stop = stop_evt
        app.state.tg_poll_task = create_task_logged(run_polling(stop_evt), name="tg_polling", log=log)
        log.ok("✅ TG 轮询：轮询任务已运行", phase="tg_poll", step="start", trace_id=get_trace_id())

    except Exception as e:
        # Best-effort: runtime apply should never break config save.
        log.warn(
            f"应用 TG 轮询状态失败（已忽略） - 原因={type(e).__name__}：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            **_runtime_policy_log_kwargs(
                key="services.runtime.apply_tg_polling:tg_polling_apply_failed",
                site="services.runtime.apply_tg_polling",
                reason="tg_polling_apply_failed",
                exception_policy="degrade-with-log",
                exc=e,
            ),
        )


async def apply_runtime_settings(app: Any, changed_keys: List[str], *, log: Any = None) -> None:
    """Apply a subset of setting changes without restarting the container."""
    log = log or _logger
    current_settings = get_settings()

    # notifier: rebuild (keep on_sent hook if available)
    try:
        on_sent = None
        ctx = getattr(app.state, "ctx", None)
        if ctx is not None:
            on_sent = getattr(ctx, "on_sent", None)

        base = build_base_notifier(current_settings)
        hooked = HookedNotifier(base, on_sent)

        # Keep TaskRegistry in hot-reload rebuilds.
        tr = getattr(app.state, "task_registry", None)
        app.state.notifier = build_notifier(current_settings, downstream=hooked, task_registry=tr)
        if ctx is not None:
            ctx.notifier = app.state.notifier
            try:
                from core.state_compat import expose_ctx

                expose_ctx(app, ctx)
            except (ImportError, AttributeError):
                log.warn_once(
                    "⚠️ 非关键异常已忽略：expose_ctx 不可用（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    **_runtime_policy_log_kwargs(
                        key="services.runtime.apply_runtime_settings:notifier_expose_ctx_unavailable",
                        site="services.runtime.apply_runtime_settings.notifier_expose_ctx",
                        reason="notifier_expose_ctx_unavailable",
                        exception_policy="best-effort",
                    ),
                )
    except (ImportError, RuntimeError, ValueError) as e:
        log.warn(
            "重建通知器失败：配置热重载时无法重新构建通知器（已降级继续）。建议：检查刚修改的通知配置项与依赖导入，必要时重启服务。",
            **_runtime_policy_log_kwargs(
                key="services.runtime.apply_runtime_settings:notifier_rebuild_failed",
                site="services.runtime.apply_runtime_settings.rebuild_notifier",
                reason="notifier_rebuild_failed",
                exception_policy="degrade-with-log",
                exc=e,
            ),
        )

    # deduper: rebuild
    if any(k in changed_keys for k in ("DEDUP_TTL_SECONDS", "DEDUP_MAX_SIZE", "DEDUP_PERSISTENT")):
        try:
            app.state.deduper = Deduper(
                ttl_seconds=current_settings.DEDUP_TTL_SECONDS,
                max_size=current_settings.DEDUP_MAX_SIZE,
                persistent=bool(getattr(current_settings, "DEDUP_PERSISTENT", False)),
            )
            ctx = getattr(app.state, "ctx", None)
            if ctx is not None:
                ctx.deduper = app.state.deduper
                try:
                    from core.state_compat import expose_ctx

                    expose_ctx(app, ctx)
                except (ImportError, AttributeError):
                    log.warn_once(
                        "⚠️ 非关键异常已忽略：expose_ctx 不可用（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                        **_runtime_policy_log_kwargs(
                            key="services.runtime.apply_runtime_settings:deduper_expose_ctx_unavailable",
                            site="services.runtime.apply_runtime_settings.deduper_expose_ctx",
                            reason="deduper_expose_ctx_unavailable",
                            exception_policy="best-effort",
                        ),
                    )
        except (ImportError, RuntimeError, ValueError) as e:
            log.warn(
                "重建去重器失败：配置热重载时无法重新构建去重器（已降级继续）。建议：检查 DEDUP_* 配置值类型/范围，必要时重启服务。",
                **_runtime_policy_log_kwargs(
                    key="services.runtime.apply_runtime_settings:deduper_rebuild_failed",
                    site="services.runtime.apply_runtime_settings.rebuild_deduper",
                    reason="deduper_rebuild_failed",
                    exception_policy="degrade-with-log",
                    exc=e,
                ),
            )

    # worker: restart if queue/concurrency changes
    if any(k in changed_keys for k in ("NOTIFIER_MAX_QUEUE_SIZE", "NOTIFIER_WORKER_CONCURRENCY")):
        worker: Optional[NotificationWorker] = getattr(app.state, "notifier_worker", None)
        handler = getattr(app.state, "notifier_handler", None)
        if handler is None:
            log.warn(
                "通知处理器未就绪：已跳过 worker 重启。建议：检查启动顺序/依赖注入是否正确，或重启服务以恢复 worker。",
                **_runtime_policy_log_kwargs(
                    key="services.runtime.apply_runtime_settings:worker_handler_missing",
                    site="services.runtime.apply_runtime_settings.worker_handler",
                    reason="worker_handler_missing",
                    exception_policy="degrade-with-log",
                ),
            )
        else:
            if worker is not None:
                try:
                    await worker.stop()
                except (RuntimeError, ValueError) as e:
                    log.warn(
                        "停止旧 worker 失败：旧 worker 无法正常停止（已降级继续启动新 worker）。建议：查看 traceback 并检查队列/任务线程状态。",
                        **_runtime_policy_log_kwargs(
                            key="services.runtime.apply_runtime_settings:worker_stop_failed",
                            site="services.runtime.apply_runtime_settings.stop_worker",
                            reason="worker_stop_failed",
                            exception_policy="degrade-with-log",
                            exc=e,
                        ),
                    )

            try:
                new_worker = NotificationWorker(handler)
                await new_worker.start()
                app.state.notifier_worker = new_worker
                ctx = getattr(app.state, "ctx", None)
                if ctx is not None:
                    ctx.notifier_worker = new_worker
                    try:
                        from core.state_compat import expose_ctx

                        expose_ctx(app, ctx)
                    except (ImportError, AttributeError):
                        log.warn_once(
                            "⚠️ 非关键异常已忽略：expose_ctx 不可用（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                            **_runtime_policy_log_kwargs(
                                key="services.runtime.apply_runtime_settings:worker_expose_ctx_unavailable",
                                site="services.runtime.apply_runtime_settings.worker_expose_ctx",
                                reason="worker_expose_ctx_unavailable",
                                exception_policy="best-effort",
                            ),
                        )
                set_enqueue_func(new_worker.enqueue)
            except (ImportError, RuntimeError, ValueError) as e:
                log.warn(
                    "启动新 worker 失败：无法创建或启动通知 worker。建议：检查 NOTIFIER_* 配置值与依赖导入，必要时重启服务。",
                    **_runtime_policy_log_kwargs(
                        key="services.runtime.apply_runtime_settings:worker_start_failed",
                        site="services.runtime.apply_runtime_settings.start_worker",
                        reason="worker_start_failed",
                        exception_policy="degrade-with-log",
                        exc=e,
                    ),
                )

    # TG bot polling: start/stop without restart
    await apply_tg_polling(app, changed_keys, log=log)

    # Forward-bridge runtime token sync
    try:
        tok = str(getattr(current_settings, "MEDIAHELP_TOKEN", "") or "").strip()
        if tok and any(k in changed_keys for k in ("MEDIAHELP_TOKEN", "MEDIAHELP_BASE")):
            from forward_bridge.http_client import set_mediahelp_token

            await asyncio.to_thread(set_mediahelp_token, tok, persist=False, source="admin_settings")
    except Exception as e:
        log.warn_once(
            "无法 sync mediahelp token to runtime。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
            **_runtime_policy_log_kwargs(
                key="services.runtime.apply_runtime_settings:mediahelp_token_sync_failed",
                site="services.runtime.apply_runtime_settings.mediahelp_token_sync",
                reason="mediahelp_token_sync_failed",
                exception_policy="degrade-with-log",
                exc=e,
            ),
        )
