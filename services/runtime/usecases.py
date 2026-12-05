from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass, field
from typing import Any, List

from core.bool_flags import parse_bool_flag
from core.exceptions import build_degraded_context
from core.logging import get_biz_logger_adapter, get_trace_id
from core.task_registry import create_task_logged
from notifier.dedup import Deduper
from notifier.hooked_notifier import HookedNotifier
from notifier.mediahelp_notify import clear_enqueue_func, set_enqueue_func
from notifier.notifier_factory import build_base_notifier, build_notifier
from notifier.worker import NotificationWorker

# Heavy business dependencies live here (services layer), NOT in admin routes.
from ports.settings_provider import get_settings

_logger = get_biz_logger_adapter("emby_notifier.runtime")
_R4A_RUNTIME_EXCEPTION_POLICY = "runtime hot apply=degrade-with-log; task stop cleanup=best-effort"


@dataclass(slots=True)
class RuntimeApplyResult:
    failures: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.failures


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


_TG_WEBHOOK_HOT_APPLY_KEYS = {
    "TG_BOT_TOKEN",
    "TG_BOT_INBOUND_ENABLED",
    "TG_BOT_MODE",
    "TG_BOT_WEBHOOK_URL",
    "TG_BOT_WEBHOOK_BASE_URL",
    "TG_BOT_WEBHOOK_SECRET",
    "TG_BOT_WEBHOOK_DROP_PENDING_UPDATES",
}


def _current_task_is_cancelling() -> bool:
    current = asyncio.current_task()
    if current is None:
        return False
    return bool(current.cancelling())


async def stop_task(task: asyncio.Task, *, timeout: float = 5.0, log: Any = None) -> None:
    """Best-effort stop of a background task."""
    log = log or _logger
    try:
        await asyncio.wait_for(task, timeout=timeout)
        return
    except asyncio.CancelledError:
        if _current_task_is_cancelling():
            raise
        # A normally cancelled task is already stopped; do not leak
        # cancellation out of this best-effort cleanup helper.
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

    if task.done():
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
    except asyncio.CancelledError:
        if _current_task_is_cancelling():
            raise
        return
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


def _desired_tg_polling(settings: Any) -> bool:
    return (
        parse_bool_flag(getattr(settings, "TG_BOT_INBOUND_ENABLED", False), default=False)
        and str(getattr(settings, "TG_BOT_MODE", "") or "").lower() == "polling"
        and bool(str(getattr(settings, "TG_BOT_TOKEN", "") or "").strip())
    )


def _find_tg_polling_service(app: Any, *, log: Any) -> Any | None:
    svc_mgr = getattr(app.state, "service_manager", None)
    if svc_mgr is None:
        return None
    try:
        return next((svc for svc in getattr(svc_mgr, "services", []) or [] if getattr(svc, "name", "") == "tg_polling"), None)
    except Exception as exc:
        log.warn_once(
            "TG 轮询：读取服务管理器失败（已降级到 legacy 轮询检查）。建议：检查 service_manager.services 是否可迭代。",
            **_runtime_policy_log_kwargs(
                key="services.runtime.apply_tg_polling:service_manager_probe_failed",
                site="services.runtime.apply_tg_polling.service_manager",
                reason="service_manager_probe_failed",
                exception_policy="degrade-with-log",
                exc=exc,
            ),
        )
        return None


def _legacy_polling_state(app: Any) -> tuple[Any, Any, bool]:
    task = getattr(app.state, "tg_poll_task", None)
    stop_evt = getattr(app.state, "tg_poll_stop", None)
    running = bool(task is not None and hasattr(task, "done") and (not task.done()))
    return task, stop_evt, running


def _set_stop_event(stop_evt: Any, *, log: Any, key: str, site: str, reason: str) -> None:
    if stop_evt is None:
        return
    try:
        stop_evt.set()
    except Exception as exc:
        log.warn_once(
            "TG 轮询：设置 stop 事件失败（已忽略）。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
            **_runtime_policy_log_kwargs(key=key, site=site, reason=reason, exception_policy="best-effort", exc=exc),
        )


async def _stop_legacy_tg_polling(app: Any, *, log: Any, key_suffix: str, warn_duplicate: bool = False) -> None:
    task, stop_evt, running = _legacy_polling_state(app)
    if not running:
        return
    if warn_duplicate:
        log.warn(
            "⚠️ 检测到重复的 Telegram 轮询任务：将停止旧任务以避免 getUpdates 冲突。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            phase="tg_poll",
            step="dedup",
            trace_id=get_trace_id(),
        )
    _set_stop_event(
        stop_evt,
        log=log,
        key=f"services.runtime.apply_tg_polling:{key_suffix}",
        site=f"services.runtime.apply_tg_polling.{key_suffix}",
        reason=f"{key_suffix}_failed",
    )
    await stop_task(task, log=log)
    app.state.tg_poll_task = None
    app.state.tg_poll_stop = None


def _managed_tg_service_running(svc: Any, *, log: Any) -> bool:
    try:
        is_running = getattr(svc, "_is_running", None)
        if callable(is_running):
            return bool(is_running())
        if hasattr(svc, "running"):
            return bool(svc.running)
    except Exception as exc:
        log.warn_once(
            "TG 轮询：读取轮询服务运行状态失败（已按未运行处理）。建议：检查 tg_polling service 状态接口。",
            **_runtime_policy_log_kwargs(
                key="services.runtime.apply_tg_polling:service_running_probe_failed",
                site="services.runtime.apply_tg_polling.service_running",
                reason="service_running_probe_failed",
                exception_policy="degrade-with-log",
                exc=exc,
            ),
        )
    return False


async def _apply_managed_tg_service(app: Any, svc: Any, changed_keys: List[str], *, desired: bool, log: Any) -> None:
    await _stop_legacy_tg_polling(app, log=log, key_suffix="legacy_stop_event", warn_duplicate=True)
    running = _managed_tg_service_running(svc, log=log)
    need_restart = _legacy_polling_needs_restart(changed_keys, running)
    if desired:
        if running and not need_restart:
            return
        if running:
            log.run("▶️ TG 轮询：重启轮询服务", phase="tg_poll", step="service_restart", trace_id=get_trace_id())
            await svc.stop()
        log.run("▶️ TG 轮询：启动轮询服务", phase="tg_poll", step="service_start", trace_id=get_trace_id())
        await svc.start()
        log.ok("✅ TG 轮询：轮询服务已运行", phase="tg_poll", step="service_start", trace_id=get_trace_id())
    else:
        log.run("▶️ TG 轮询：停止轮询服务", phase="tg_poll", step="service_stop", trace_id=get_trace_id())
        await svc.stop()
        log.ok("✅ TG 轮询：轮询服务已停止", phase="tg_poll", step="service_stop", trace_id=get_trace_id())


def _legacy_polling_needs_restart(changed_keys: List[str], running: bool) -> bool:
    restart_keys = {"TG_BOT_POLL_OFFSET_PATH", "TG_BOT_POLL_DROP_PENDING_UPDATES"}
    return bool(running and any(key in changed_keys for key in restart_keys))


async def _start_legacy_tg_polling(app: Any, *, log: Any, restart: bool) -> None:
    step = "restart" if restart else "start"
    log.run(f"▶️ TG 轮询：{'重启' if restart else '启动'}轮询任务", phase="tg_poll", step=step, trace_id=get_trace_id())
    from tg_bot.infra.polling import run_polling  # local import to avoid import-time side effects

    stop_evt = asyncio.Event()
    app.state.tg_poll_stop = stop_evt
    app.state.tg_poll_task = create_task_logged(run_polling(stop_evt), name="tg_polling", log=log)
    log.ok("✅ TG 轮询：轮询任务已运行", phase="tg_poll", step="start", trace_id=get_trace_id())


async def _apply_legacy_tg_polling(app: Any, changed_keys: List[str], *, desired: bool, log: Any) -> None:
    _task, _stop_evt, running = _legacy_polling_state(app)
    need_restart = _legacy_polling_needs_restart(changed_keys, running)
    if not desired:
        if running:
            log.run("▶️ TG 轮询：停止轮询任务", phase="tg_poll", step="stop", trace_id=get_trace_id())
            await _stop_legacy_tg_polling(app, log=log, key_suffix="stop_event")
            log.ok("✅ TG 轮询：轮询任务已停止", phase="tg_poll", step="stop", trace_id=get_trace_id())
        return
    if running and not need_restart:
        return
    if running:
        await _stop_legacy_tg_polling(app, log=log, key_suffix="restart_stop_event")
    await _start_legacy_tg_polling(app, log=log, restart=running)


async def apply_tg_polling(app: Any, changed_keys: List[str], *, log: Any = None) -> None:
    """Start/stop Telegram polling mode after settings are saved."""
    log = log or _logger
    if app is None:
        log.detail("TG 轮询：app 为空，已跳过", trace_id=get_trace_id())
        return
    try:
        desired = _desired_tg_polling(get_settings())
        service = _find_tg_polling_service(app, log=log)
        if service is not None:
            await _apply_managed_tg_service(app, service, changed_keys, desired=desired, log=log)
            return
        await _apply_legacy_tg_polling(app, changed_keys, desired=desired, log=log)
    except Exception as exc:
        log.warn(
            f"应用 TG 轮询状态失败（已忽略） - 原因={type(exc).__name__}：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            **_runtime_policy_log_kwargs(
                key="services.runtime.apply_tg_polling:tg_polling_apply_failed",
                site="services.runtime.apply_tg_polling",
                reason="tg_polling_apply_failed",
                exception_policy="degrade-with-log",
                exc=exc,
            ),
        )


def _expose_ctx_best_effort(app: Any, ctx: Any, *, log: Any, key: str, site: str, reason: str) -> None:
    try:
        from core.state_compat import expose_ctx

        expose_ctx(app, ctx)
    except (ImportError, AttributeError):
        log.warn_once(
            "⚠️ 非关键异常已忽略：expose_ctx 不可用（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            **_runtime_policy_log_kwargs(key=key, site=site, reason=reason, exception_policy="best-effort"),
        )


# 构建通知链时读取的配置：渠道（build_base_notifier）、聚合外壳（build_notifier）、Telegram 渠道
# 构造时缓存的值。其余 NOTIFIER_*（队列、并发、重试、死信目录）由 worker 或发送时现读，
# 改了不用重建。只在这些键变化时重建；已有的聚合器留着，只换下游渠道。新增渠道要把它读的键补进来。
_NOTIFIER_CHAIN_KEYS = frozenset(
    {
        "NOTIFIER_DRY_RUN",
        "NOTIFIER_TYPES",
        "NOTIFIER_STRICT",
        "CONFIG_STRICT",
        "NOTIFIER_SEND_PARALLEL",
        "NOTIFIER_SEND_REQUIRE_ALL",
        "NOTIFIER_CHANNEL_TIMEOUT_SEC",
        "NOTIFIER_AGGREGATE_WINDOW",
        "TG_BOT_TOKEN",
        "TG_CHAT_ID",
        "TG_PARSE_MODE",
    }
)


def _notifier_chain_changed(changed_keys: List[str]) -> bool:
    return any(str(key or "").strip().upper() in _NOTIFIER_CHAIN_KEYS for key in changed_keys or [])


async def _rebuild_notifier(app: Any, current_settings: Any, changed_keys: List[str], *, log: Any) -> None:
    if not _notifier_chain_changed(changed_keys):
        return
    try:
        ctx = getattr(app.state, "ctx", None)
        on_sent = getattr(ctx, "on_sent", None) if ctx is not None else None
        # 用启动时的注册表：默认注册表没有注入 TG caller，渠道会退回 LocalTelegramFallbackCaller。
        registry = getattr(app.state, "notifier_registry", None)
        if registry is not None and "TG_BOT_TOKEN" in changed_keys:
            from integrations.telegram_caller_deps import inject_telegram_caller

            inject_telegram_caller(registry, current_settings)
        hooked = HookedNotifier(build_base_notifier(current_settings, registry=registry), on_sent)
        previous = getattr(app.state, "notifier", None)
        retarget = getattr(previous, "retarget", None)
        if callable(retarget):
            # 另起一个聚合器的话，旧的攒的几集要么提前发掉（一组拆成两条），要么发到旧渠道（改了 TG_CHAT_ID 还发到旧群）。
            # 留着它只换下游渠道；窗口改成 0 也留着：之后的通知直接透传，攒着的几集按原定时间发到新渠道，退出时照样排空。
            retarget(hooked)
        else:
            replacement = build_notifier(current_settings, downstream=hooked, task_registry=getattr(app.state, "task_registry", None))
            close = getattr(previous, "aclose", None)
            if callable(close):
                await close()
            app.state.notifier = replacement
        if ctx is not None:
            ctx.notifier = app.state.notifier
            _expose_ctx_best_effort(
                app,
                ctx,
                log=log,
                key="services.runtime.apply_runtime_settings:notifier_expose_ctx_unavailable",
                site="services.runtime.apply_runtime_settings.notifier_expose_ctx",
                reason="notifier_expose_ctx_unavailable",
            )
    except (ImportError, RuntimeError, ValueError) as exc:
        log.warn(
            "重建通知器失败：配置热重载时无法重新构建通知器（已降级继续）。建议：检查刚修改的通知配置项与依赖导入，必要时重启服务。",
            **_runtime_policy_log_kwargs(
                key="services.runtime.apply_runtime_settings:notifier_rebuild_failed",
                site="services.runtime.apply_runtime_settings.rebuild_notifier",
                reason="notifier_rebuild_failed",
                exception_policy="degrade-with-log",
                exc=exc,
            ),
        )


def _deduper_changed(changed_keys: List[str]) -> bool:
    return any(key in changed_keys for key in ("DEDUP_TTL_SECONDS", "DEDUP_MAX_SIZE", "DEDUP_PERSISTENT"))


async def _rebuild_deduper_if_needed(app: Any, current_settings: Any, changed_keys: List[str], *, log: Any) -> None:
    if not _deduper_changed(changed_keys):
        return
    try:
        app.state.deduper = Deduper(
            ttl_seconds=current_settings.DEDUP_TTL_SECONDS,
            max_size=current_settings.DEDUP_MAX_SIZE,
            persistent=parse_bool_flag(getattr(current_settings, "DEDUP_PERSISTENT", False), default=False),
        )
        ctx = getattr(app.state, "ctx", None)
        if ctx is not None:
            ctx.deduper = app.state.deduper
            _expose_ctx_best_effort(
                app,
                ctx,
                log=log,
                key="services.runtime.apply_runtime_settings:deduper_expose_ctx_unavailable",
                site="services.runtime.apply_runtime_settings.deduper_expose_ctx",
                reason="deduper_expose_ctx_unavailable",
            )
    except (ImportError, RuntimeError, ValueError) as exc:
        log.warn(
            "重建去重器失败：配置热重载时无法重新构建去重器（已降级继续）。建议：检查 DEDUP_* 配置值类型/范围，必要时重启服务。",
            **_runtime_policy_log_kwargs(
                key="services.runtime.apply_runtime_settings:deduper_rebuild_failed",
                site="services.runtime.apply_runtime_settings.rebuild_deduper",
                reason="deduper_rebuild_failed",
                exception_policy="degrade-with-log",
                exc=exc,
            ),
        )


def _pipeline_changed(changed_keys: List[str]) -> bool:
    return any(key in changed_keys for key in ("PIPELINE_STEPS", "PIPELINE_STEPS_BY_SOURCE"))


def _invalidate_pipeline_caches_if_needed(changed_keys: List[str], *, log: Any) -> None:
    if not _pipeline_changed(changed_keys):
        return
    try:
        from notifier.service import dispatch, step_runner

        step_runner.clear_default_runner()
        dispatch.clear_runner_cache()
    except (ImportError, RuntimeError, AttributeError) as exc:
        log.warn(
            "清理通知 pipeline 缓存失败：配置热重载时无法清理 StepRunner 缓存（已降级继续）。建议：检查 pipeline 配置模块导入，必要时重启服务。",
            **_runtime_policy_log_kwargs(
                key="services.runtime.apply_runtime_settings:pipeline_cache_clear_failed",
                site="services.runtime.apply_runtime_settings.pipeline_cache",
                reason="pipeline_cache_clear_failed",
                exception_policy="degrade-with-log",
                exc=exc,
            ),
        )


def _worker_changed(changed_keys: List[str]) -> bool:
    return any(key in changed_keys for key in ("NOTIFIER_MAX_QUEUE_SIZE", "NOTIFIER_WORKER_CONCURRENCY"))


async def _stop_old_worker(worker: NotificationWorker | None, *, log: Any) -> None:
    if worker is None:
        return
    try:
        await worker.stop()
    except (RuntimeError, ValueError) as exc:
        log.warn(
            "停止旧 worker 失败：旧 worker 无法正常停止（已降级继续启动新 worker）。建议：查看 traceback 并检查队列/任务线程状态。",
            **_runtime_policy_log_kwargs(
                key="services.runtime.apply_runtime_settings:worker_stop_failed",
                site="services.runtime.apply_runtime_settings.stop_worker",
                reason="worker_stop_failed",
                exception_policy="degrade-with-log",
                exc=exc,
            ),
        )


def _clear_worker_runtime_state(app: Any) -> None:
    clear_enqueue_func()
    app.state.notifier_worker = None
    ctx = getattr(app.state, "ctx", None)
    if ctx is not None:
        ctx.notifier_worker = None


async def _restart_worker_if_needed(app: Any, changed_keys: List[str], *, log: Any) -> list[str]:
    if not _worker_changed(changed_keys):
        return []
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
        return []
    await _stop_old_worker(getattr(app.state, "notifier_worker", None), log=log)
    _clear_worker_runtime_state(app)
    if await _start_new_worker(app, handler, log=log):
        return []
    _clear_worker_runtime_state(app)
    return ["worker_start_failed"]


async def _start_new_worker(app: Any, handler: Any, *, log: Any) -> bool:
    try:
        new_worker = NotificationWorker(handler)
        await new_worker.start()
        app.state.notifier_worker = new_worker
        ctx = getattr(app.state, "ctx", None)
        if ctx is not None:
            ctx.notifier_worker = new_worker
            _expose_ctx_best_effort(
                app,
                ctx,
                log=log,
                key="services.runtime.apply_runtime_settings:worker_expose_ctx_unavailable",
                site="services.runtime.apply_runtime_settings.worker_expose_ctx",
                reason="worker_expose_ctx_unavailable",
            )
        set_enqueue_func(new_worker.enqueue)
        return True
    except (ImportError, RuntimeError, ValueError) as exc:
        log.warn(
            "启动新 worker 失败：无法创建或启动通知 worker。建议：检查 NOTIFIER_* 配置值与依赖导入，必要时重启服务。",
            **_runtime_policy_log_kwargs(
                key="services.runtime.apply_runtime_settings:worker_start_failed",
                site="services.runtime.apply_runtime_settings.start_worker",
                reason="worker_start_failed",
                exception_policy="degrade-with-log",
                exc=exc,
            ),
        )
        return False


async def _sync_mediahelp_token(current_settings: Any, changed_keys: List[str], *, log: Any) -> None:
    from application.usecases.subscription_entrypoints import native_selected

    if native_selected(current_settings):
        return
    try:
        token = str(getattr(current_settings, "MEDIAHELP_TOKEN", "") or "").strip()
        if not any(key in changed_keys for key in ("MEDIAHELP_TOKEN", "MEDIAHELP_BASE")):
            return
        if not token:
            from forward_bridge.auth_state import get_mediahelp_state

            get_mediahelp_state().set_token("", persist=False)
            return
        from forward_bridge.http_client import set_mediahelp_token

        await asyncio.to_thread(set_mediahelp_token, token, persist=False, source="admin_settings")
    except Exception as exc:
        log.warn_once(
            "无法 sync mediahelp token to runtime。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。",
            **_runtime_policy_log_kwargs(
                key="services.runtime.apply_runtime_settings:mediahelp_token_sync_failed",
                site="services.runtime.apply_runtime_settings.mediahelp_token_sync",
                reason="mediahelp_token_sync_failed",
                exception_policy="degrade-with-log",
                exc=exc,
            ),
        )


async def _reset_hdhive_login_cache(changed_keys: List[str], *, log: Any) -> None:
    # 签到每次都现读账号列表；TG 解锁却缓存了第一个账号的登录令牌，有效期内不再读列表。
    # 账号列表变了就清掉，下次解锁按新列表重新登录。
    if "HDHIVE_ACCOUNTS" not in changed_keys:
        return
    try:
        from tg_bot.features.hdhive.auth import clear_token
    except ImportError as exc:
        log.warn(
            "⚠️ 保存 HDHive 账号后没能清掉 TG 解锁的登录缓存：解锁可能仍用旧账号，直到令牌过期。建议：重启服务。",
            **_runtime_policy_log_kwargs(
                key="services.runtime.apply_runtime_settings:hdhive_login_cache_reset_failed",
                site="services.runtime.apply_runtime_settings.reset_hdhive_login_cache",
                reason="hdhive_auth_import_failed",
                exception_policy="degrade-with-log",
                exc=exc,
            ),
        )
        return
    # clear_token 要拿登录用的线程锁，登录进行中时会等它结束；放到线程里，不卡事件循环。
    await asyncio.to_thread(clear_token)


async def apply_tg_webhook(app: Any, changed_keys: List[str], *, log: Any = None) -> None:
    """Refresh Telegram webhook registration for runtime-applied webhook settings."""
    del app
    log = log or _logger
    changed = {str(k or "").strip().upper() for k in (changed_keys or [])}
    if not changed.intersection(_TG_WEBHOOK_HOT_APPLY_KEYS):
        return

    try:
        s = get_settings()
        mode = str(getattr(s, "TG_BOT_MODE", "") or "").strip().lower()
        inbound_enabled = parse_bool_flag(getattr(s, "TG_BOT_INBOUND_ENABLED", False), default=False)

        from tg_bot.infra.webhook_setup import delete_webhook, ensure_webhook

        if mode == "webhook" and inbound_enabled:
            await ensure_webhook()
            return
        await delete_webhook()
    except (ImportError, RuntimeError, ValueError, TypeError, AttributeError) as e:
        log.warn(
            "应用 TG Webhook 状态失败（已忽略）。建议：检查 TG_BOT_WEBHOOK_* 配置与 Telegram API 连通性，必要时重新保存配置或重启服务。",
            **_runtime_policy_log_kwargs(
                key="services.runtime.apply_tg_webhook:webhook_apply_failed",
                site="services.runtime.apply_tg_webhook",
                reason="webhook_apply_failed",
                exception_policy="degrade-with-log",
                exc=e,
            ),
        )


# Python Rapid captures runtime options and the 115 Cookie when it starts.
_NETDISK_RAPID_HOT_APPLY_PREFIXES = ("NETDISK_RAPID_",)
_NETDISK_RAPID_HOT_APPLY_KEYS = {
    "CLOUD115_COOKIE",
}


def _netdisk_rapid_changed(changed_keys: List[str]) -> bool:
    for key in changed_keys or []:
        kk = str(key or "").strip().upper()
        if not kk:
            continue
        if kk.startswith("NETDISK_RAPID_OPENLIST_"):
            continue
        if kk in _NETDISK_RAPID_HOT_APPLY_KEYS:
            return True
        if any(kk.startswith(prefix) for prefix in _NETDISK_RAPID_HOT_APPLY_PREFIXES):
            return True
    return False


async def _rebuild_netdisk_rapid_if_needed(app: Any, changed_keys: List[str], *, log: Any) -> None:
    """Rebuild the netdisk-rapid runtime in place when its config changed.

    Restart the singleton against fresh runtime settings and the 115 Cookie.

    Degrade-with-log policy: any failure is logged, never propagated — a broken
    rebuild must not roll back an otherwise-valid config save.
    """
    if not _netdisk_rapid_changed(changed_keys):
        return
    bag = getattr(getattr(app, "state", None), "bootstrap_bag", None)
    factory = getattr(bag, "netdisk_rapid_factory", None)
    if factory is None:
        return
    try:
        await factory.shutdown(app)
        runtime = await factory.startup(app, task_registry=getattr(bag, "task_registry", None))
        # Re-point the TG bot facade provider at the new runtime (or clear it when
        # rapid ended up disabled by the new config).
        try:
            from tg_bot.features.rapid.service import set_rapid_facade_provider

            if runtime is None:
                set_rapid_facade_provider(None)
            else:
                set_rapid_facade_provider(lambda: getattr(app.state, "netdisk_rapid", None))
        except ImportError:
            pass
    except Exception as exc:
        log.warn(
            "重建网盘秒传运行时失败：新 Rapid/115 配置未热生效。建议：检查 NETDISK_RAPID_*/CLOUD115_COOKIE 配置后重试或重启。",
            **_runtime_policy_log_kwargs(
                key="services.runtime.apply_runtime_settings:netdisk_rapid_rebuild_failed",
                site="services.runtime.apply_runtime_settings.rebuild_netdisk_rapid",
                reason="netdisk_rapid_rebuild_failed",
                exception_policy="degrade-with-log",
                exc=exc,
            ),
        )


async def apply_runtime_settings(app: Any, changed_keys: List[str], *, log: Any = None) -> RuntimeApplyResult:
    """Apply a subset of setting changes without restarting the container."""
    log = log or _logger
    current_settings = get_settings()
    failures: list[str] = []
    _invalidate_pipeline_caches_if_needed(changed_keys, log=log)
    await _rebuild_notifier(app, current_settings, changed_keys, log=log)
    await _rebuild_deduper_if_needed(app, current_settings, changed_keys, log=log)
    failures.extend(await _restart_worker_if_needed(app, changed_keys, log=log))
    await apply_tg_polling(app, changed_keys, log=log)
    await apply_tg_webhook(app, changed_keys, log=log)
    await _sync_mediahelp_token(current_settings, changed_keys, log=log)
    await _reset_hdhive_login_cache(changed_keys, log=log)
    await _rebuild_netdisk_rapid_if_needed(app, changed_keys, log=log)
    return RuntimeApplyResult(failures=failures)
