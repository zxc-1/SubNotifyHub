"""Lifecycle hook registry for FastAPI lifespan.

Each hook is responsible for a single subsystem. Heavy dependencies are imported
inside hook functions to avoid a "god module" import graph and reduce merge
conflicts.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, List

from fastapi import FastAPI

from application.usecases.subscription_entrypoints import native_selected
from core.logging import get_biz_logger_adapter
from core.roles import is_api_role, is_worker_role

from .hooks import Hook

logger = get_biz_logger_adapter("emby_notifier.bootstrap")


def build_bag(
    *,
    settings: Any,
    poster_cache_dir: Any,
    recent_store_path: Any,
    store_max: int,
    display_max: int,
    api_max: int,
    settings_provider: Any = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        settings=settings,
        settings_provider=settings_provider,
        poster_cache_dir=poster_cache_dir,
        recent_store_path=recent_store_path,
        store_max=int(store_max or 0),
        display_max=int(display_max or 0),
        api_max=int(api_max or 0),
        # Filled during startup
        tg_bot_api=None,
        poster_cache=None,
        recent_store=None,
        history=None,
        deduper=None,
        notifier=None,
        handler=None,
        on_sent=None,
        worker=None,
        forward_bridge_enqueue=None,
        rex_shared_state=None,
        task_registry=None,
        service_manager=None,
        crawler_import=None,
    )


# ---------------------------------------------------------------------------
# Startup hooks
# ---------------------------------------------------------------------------


async def _init_http_client(app: FastAPI, bag: Any) -> None:
    from core.http import create_http_client

    await create_http_client()


async def _init_mediahelp_runtime(app: FastAPI, bag: Any) -> None:
    # Init MediaHelp runtime (lazy token restore) after logging is ready.
    from forward_bridge.http_client import init_mediahelp_runtime

    await asyncio.to_thread(init_mediahelp_runtime, load_disk=True, load_settings=True)


async def _inject_telegram_port(app: FastAPI, bag: Any) -> None:
    from ports.tg_bot_api import set_tg_bot_api
    from tg_bot.infra.telegram_api_adapter import TelegramBotApiAdapter

    api = TelegramBotApiAdapter()
    bag.tg_bot_api = api
    set_tg_bot_api(api)


async def _init_build_info_metric(app: FastAPI, bag: Any) -> None:
    from core.metrics import metrics

    metrics.set_gauge("app_build_info", 1.0, labels={"version": str(getattr(bag.settings, "APP_VERSION", "unknown"))})


async def _selfcheck(app: FastAPI, bag: Any) -> None:
    from core.selfcheck import run_selfcheck

    run_selfcheck()


async def _preflight(app: FastAPI, bag: Any) -> None:
    from bootstrap.bootstrap_preflight import run_preflight_checks

    run_preflight_checks(
        app=app,
        settings=bag.settings,
        poster_cache_dir=bag.poster_cache_dir,
        recent_store_path=bag.recent_store_path,
    )


async def _init_persistence(app: FastAPI, bag: Any) -> None:
    from bootstrap.bootstrap_wiring import init_persistence

    poster_cache, recent_store, history = await init_persistence(
        app=app,
        settings=bag.settings,
        poster_cache_dir=bag.poster_cache_dir,
        recent_store_path=bag.recent_store_path,
        store_max=bag.store_max,
        display_max=bag.display_max,
        api_max=bag.api_max,
    )
    bag.poster_cache = poster_cache
    bag.recent_store = recent_store
    bag.history = history


async def _init_admin_credentials(app: FastAPI, bag: Any) -> None:
    from bootstrap.bootstrap_wiring import init_admin_credentials_or_raise

    init_admin_credentials_or_raise(app=app, settings=bag.settings)


async def _init_deduper(app: FastAPI, bag: Any) -> None:
    from bootstrap.bootstrap_wiring import init_deduper

    bag.deduper = init_deduper(app=app, settings=bag.settings)


async def _init_dedup_clean_runtime(app: FastAPI, bag: Any) -> None:
    """Install the provenance-aware clean runtime before request handling."""

    from services.dedup.bootstrap import init_clean_runtime

    bag.dedup_clean_runtime = init_clean_runtime()
    app.state.dedup_clean_runtime = bag.dedup_clean_runtime


async def _wire_core_context(app: FastAPI, bag: Any) -> None:
    """Build notifier/handler/worker + expose runtime ctx."""

    from bootstrap.bootstrap_wiring import (
        build_context_and_expose,
        build_handler,
        build_notifier_chain,
        build_on_sent,
        start_worker,
    )
    from core.task_registry import TaskRegistry

    # Health counters helpers
    def _push_recent_notify() -> None:
        try:
            app.state._recent_notify_times.append(datetime.now(timezone.utc).timestamp())
        except Exception as e:
            logger.fail("发生未预期异常：recent_notify_times 写入失败。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。", exc=e)

    def _push_recent_notify_attempt() -> None:
        try:
            app.state._recent_notify_attempt_times.append(datetime.now(timezone.utc).timestamp())
        except Exception as e:
            logger.fail("发生未预期异常：recent_notify_attempt_times 写入失败。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。", exc=e)

    on_sent = build_on_sent(
        app=app,
        recent_store=bag.recent_store,
        history=bag.history,
        push_notify=_push_recent_notify,
    )
    bag.on_sent = on_sent

    # Background tasks (aggregator flush etc.)
    task_registry = TaskRegistry()
    app.state.task_registry = task_registry
    bag.task_registry = task_registry

    # Expose TaskRegistry for feature layers (e.g. TG bot background jobs).
    # Fail-safe: injection failure should never block app startup.
    try:
        from ports.task_registry import set_task_registry

        set_task_registry(task_registry)
        logger.ok(
            "✅ 后台任务注册器已注入：业务层可创建后台任务，并在退出时统一回收。",
            step="bootstrap",
            phase="task_registry.inject",
        )
    except Exception:
        logger.warn(
            "⚠️ 注入 TaskRegistry 失败：将降级为直接 create_task（不影响主流程）。"
            "影响：退出时可能存在悬挂任务。建议：检查 ports.task_registry 是否可导入、以及引导流程是否完整。",
            exc_info=True,
            step="bootstrap",
            phase="task_registry.inject",
        )

    notifier = build_notifier_chain(app=app, settings=bag.settings, task_registry=task_registry, on_sent=on_sent)
    handler = build_handler(app=app, push_attempt=_push_recent_notify_attempt)
    worker = await start_worker(app=app, handler=handler)

    bag.notifier = notifier
    bag.handler = handler
    bag.worker = worker

    # Central runtime context (preferred)
    build_context_and_expose(
        app=app,
        settings=bag.settings,
        poster_cache=bag.poster_cache,
        recent_store=bag.recent_store,
        deduper=bag.deduper,
        notifier=notifier,
        worker=worker,
        handler=handler,
        on_sent=on_sent,
        display_max=bag.display_max,
        history=bag.history,
    )


async def _plugin_startup_hooks(app: FastAPI, bag: Any) -> None:
    reg = getattr(app.state, "plugin_registry", None)
    if reg is None:
        return
    await reg.run_startup(app=app, settings=bag.settings)


async def _init_netdisk_rapid_runtime(app: FastAPI, bag: Any) -> None:
    from services.netdisk_rapid.runtime_factory import NetdiskRapidRuntimeFactory
    from tg_bot.features.rapid.service import resume_rapid_terminal_notifications, set_rapid_facade_provider

    factory = getattr(bag, "netdisk_rapid_factory", None)
    if factory is None:
        factory = NetdiskRapidRuntimeFactory(settings=bag.settings)
        bag.netdisk_rapid_factory = factory
    runtime = await factory.startup(app, task_registry=getattr(bag, "task_registry", None))
    if runtime is None:
        set_rapid_facade_provider(None)
    else:
        set_rapid_facade_provider(lambda: getattr(app.state, "netdisk_rapid", None))
        await resume_rapid_terminal_notifications()


async def _init_media_workflows(app: FastAPI, bag: Any) -> None:
    from ports.settings_provider import get_settings
    from services.media_workflows.runtime import MediaWorkflowsRuntime

    async def crawler_pool():
        return getattr(app.state, "crawler_db_pool", None)

    runtime = MediaWorkflowsRuntime(
        bag.settings,
        tasks=getattr(bag, "task_registry", None),
        rapid=getattr(app.state, "netdisk_rapid", None),
        crawler_pool=crawler_pool,
        notification_settings=get_settings,
    )
    app.state.media_workflows = runtime
    await runtime.start()
    app.state.media_telegram = runtime.telegram
    from services.dedup.bootstrap import set_artifact_catalog

    set_artifact_catalog(runtime.strm_store if runtime.ready else None)
    if runtime.ready and getattr(app.state, "dedup_clean_runtime", None) is not None:
        from services.dedup.services.scanner import get_media_scanner
        from services.dedup.stores.task_store import get_task_store
        from services.media_workflows.jobs.task_center import DedupTaskCenter

        runtime.task_center.engines["dedup"] = DedupTaskCenter(get_media_scanner(), get_task_store())


async def _stop_media_workflows(app: FastAPI, _bag: Any) -> None:
    from services.dedup.bootstrap import set_artifact_catalog

    set_artifact_catalog(None)
    runtime = getattr(app.state, "media_workflows", None)
    if runtime is not None:
        await runtime.stop()


async def _init_crawler_import_runtime(app: FastAPI, bag: Any) -> None:
    from services.crawler.import_runtime import build_crawler_import_runtime

    runtime = await build_crawler_import_runtime(app, settings=bag.settings)
    bag.crawler_import = runtime


async def _set_forward_bridge_enqueue(app: FastAPI, bag: Any) -> None:
    from notifier.mediahelp_notify import set_enqueue_func

    if bag.worker is None:
        return
    bag.forward_bridge_enqueue = bag.worker.enqueue
    set_enqueue_func(bag.forward_bridge_enqueue)


async def _init_rex_shared_state(app: FastAPI, bag: Any) -> None:
    state = getattr(app.state, "rex_shared_state", None)
    if state is None or getattr(bag, "rex_shared_state", None) is state:
        return
    bag.rex_shared_state = state
    await state.start()


async def _init_rex_session_backend(app: FastAPI, _bag: Any) -> None:
    await app.state.rex_service.start()


def _register_websocket_dispatch(svc_mgr: Any, bag: Any) -> None:
    """注册 WebSocket 分发服务（仅 API 角色 + WEBSOCKET_ENABLED 开关）。

    任何异常都降级跳过：实时推送不可用时前端会自动回退到轮询，不应阻断启动。
    """
    try:
        if not is_api_role():
            return
        if not bool(getattr(bag.settings, "WEBSOCKET_ENABLED", True)):
            logger.detail("WebSocket 实时推送已禁用（WEBSOCKET_ENABLED=false），跳过分发服务注册。")
            return
        from core.websocket import WebSocketDispatchService

        svc_mgr.add(WebSocketDispatchService(registry=bag.task_registry), critical=False)
    except Exception:
        logger.warn(
            "⚠️ 注册 WebSocket 分发服务失败：已降级继续启动。影响：实时推送不可用，前端将回退到轮询。建议：查看 traceback 修复后重启。",
            exc_info=True,
            step="bootstrap",
            phase="services.register",
        )


def _build_tg_health_caller() -> Any | None:
    """115 健康检查、HDHive 签到通知用的 TG caller：总是建，每次发送现读 TG_BOT_TOKEN。

    启动时没填 Token 也建：之后在配置页填上、或改了 Token，不用重启就按新的发。
    """
    try:
        from integrations.telegram_client import TelegramBotCaller
        from settings.runtime import get_settings

        return TelegramBotCaller(timeout=20.0, token_provider=lambda: getattr(get_settings(), "TG_BOT_TOKEN", ""))
    except Exception:
        logger.warn_once(
            "⚠️ 初始化 Telegram 健康检查客户端失败：已忽略并继续启动。影响：部分健康检查可能不可用。建议：检查 TG_BOT_TOKEN/网络/代理配置。",
            key="bootstrap.telegram_health.init",
            exc_info=True,
            step="bootstrap",
            phase="services.register",
        )
        return None


async def _register_services(app: FastAPI, bag: Any) -> None:
    from core.services import PosterCacheEvictService, ServiceManager

    svc_mgr = ServiceManager()
    app.state.service_manager = svc_mgr
    bag.service_manager = svc_mgr

    # Cache eviction is non-critical (degrade if it fails).
    svc_mgr.add(PosterCacheEvictService(poster_cache=bag.poster_cache, registry=bag.task_registry), critical=False)

    # Dashboard health is optional and should never block startup.
    try:
        from core.services import DashboardHealthService

        svc_mgr.add(DashboardHealthService(app=app, registry=bag.task_registry, interval_sec=60.0), critical=False)
    except Exception:
        logger.warn(
            "⚠️ 初始化 Dashboard 健康检查服务失败：已降级继续启动。影响：管理页健康状态可能不更新。建议：检查依赖注入/配置并修复后重启。",
            exc_info=True,
            step="bootstrap",
            phase="services.register",
        )

    # WebSocket 分发服务：仅在 API 角色（承载 /ws 连接的进程）启动；受 WEBSOCKET_ENABLED 开关控制。
    # 必须在下方 worker-only 早返回之前注册，否则 api-only 部署不会启动分发服务。
    _register_websocket_dispatch(svc_mgr, bag)

    # Worker-only services
    if not is_worker_role():
        return

    from core.services import Cloud115HealthService, HDHiveCheckinService, HotlistService
    from tg_bot.services import TgPollingService

    tg_health = _build_tg_health_caller()

    svc_mgr.add(TgPollingService(registry=bag.task_registry), critical=False)
    svc_mgr.add(HotlistService(registry=bag.task_registry), critical=False)
    svc_mgr.add(Cloud115HealthService(app=app, registry=bag.task_registry, tg=tg_health), critical=False)
    # Optional: HDHive daily check-in (multi-account)
    svc_mgr.add(HDHiveCheckinService(registry=bag.task_registry, tg=tg_health), critical=False)

    # Optional crawler (isolated feature)
    try:
        from crawler.config import load_crawler_config

        cfg = load_crawler_config()
        if cfg.enabled:
            from crawler.service import CrawlerService

            svc_mgr.add(CrawlerService(app=app, registry=bag.task_registry), critical=False)
            logger.ok(
                "采集服务已启用：Crawler 服务已注册并将按配置运行。无需操作。",
                step="bootstrap",
                phase="crawler.enabled",
            )
        else:
            logger.ok(
                "采集服务未启用：Crawler 未开启，将跳过注册。无需操作。",
                step="bootstrap",
                phase="crawler.disabled",
            )
    except Exception:
        logger.warn(
            "⚠️ 初始化采集服务失败：已降级继续启动。影响：采集/爬虫相关功能不可用。建议：检查 crawler 配置/依赖并修复后重启。",
            exc_info=True,
            step="bootstrap",
            phase="crawler.init",
        )


async def _ensure_tg_webhook_if_needed(app: FastAPI, bag: Any) -> None:
    # TG Bot inbound: webhook mode bootstrap (one-shot, not a loop)
    from settings.runtime import get_settings

    cur = get_settings()
    mode = str(getattr(cur, "TG_BOT_MODE", "polling") or "polling").strip().lower()
    if mode != "webhook":
        return

    from tg_bot.infra.webhook_setup import ensure_webhook

    await ensure_webhook()


async def _start_services(app: FastAPI, bag: Any) -> None:
    svc_mgr = getattr(bag, "service_manager", None)
    if svc_mgr is None:
        return
    # Start optional services with continue_on_error=True; critical services (if any)
    # will still fail-fast inside ServiceManager.
    await svc_mgr.start_all(continue_on_error=True)


async def _resume_dedup_ingest_monitor(app: FastAPI, bag: Any) -> None:
    """接着跑上次停服前还在等待的入库监控重查；没有记录时什么都不做。"""
    from services.dedup.services.ingest_monitor import resume_ingest_retries

    await resume_ingest_retries()


def startup_hooks() -> List[Hook]:
    return [
        Hook("http_client: init", _init_http_client, critical=True, title="初始化 HTTP 客户端"),
        Hook(
            "mediahelp runtime: init",
            _init_mediahelp_runtime,
            critical=False,
            when=lambda _app, bag: not native_selected(bag.settings),
            title="初始化 MediaHelp 运行时",
        ),
        Hook("telegram_api: inject", _inject_telegram_port, critical=True, title="注入 Telegram 客户端"),
        Hook("metrics: build_info", _init_build_info_metric, critical=False, title="初始化构建信息指标"),
        Hook("selfcheck", _selfcheck, critical=True, title="启动自检"),
        Hook("preflight", _preflight, critical=True, title="启动前检查"),
        Hook("persistence: init", _init_persistence, critical=True, title="初始化持久化"),
        Hook("admin_credentials: init", _init_admin_credentials, critical=True, title="初始化管理员凭证"),
        Hook("deduper: init", _init_deduper, critical=True, title="初始化去重器"),
        Hook("dedup_clean: init", _init_dedup_clean_runtime, critical=True, title="初始化 Dedup 清理运行时"),
        Hook("core_context: wire", _wire_core_context, critical=True, title="装配核心上下文"),
        Hook("netdisk_rapid: startup", _init_netdisk_rapid_runtime, critical=True, title="初始化网盘秒传运行时"),
        Hook("media_workflows: startup", _init_media_workflows, critical=False, title="初始化原生媒体工作流"),
        Hook("crawler_import: startup", _init_crawler_import_runtime, critical=True, title="初始化爬虫导入运行时"),
        Hook("plugins: startup", _plugin_startup_hooks, critical=True, title="启动插件"),
        Hook("forward_bridge: enqueue", _set_forward_bridge_enqueue, critical=False, title="启用转发桥"),
        Hook(
            "rex_bridge: state start",
            _init_rex_shared_state,
            critical=True,
            when=lambda app, _bag: getattr(app.state, "rex_shared_state", None) is not None,
            title="启动共享订阅状态",
        ),
        Hook(
            "rex_bridge: session backend",
            _init_rex_session_backend,
            critical=False,
            when=lambda app, _bag: getattr(app.state, "rex_service", None) is not None,
            title="同步 Rex 会话后端",
        ),
        Hook("services: register", _register_services, critical=True, title="注册服务"),
        Hook("tg_webhook: ensure", _ensure_tg_webhook_if_needed, critical=False, when=lambda _a, _b: is_api_role(), title="确保 TG Webhook"),
        Hook("services: start", _start_services, critical=True, title="启动服务"),
        Hook("dedup_ingest_monitor: resume", _resume_dedup_ingest_monitor, critical=False, title="接着跑入库监控重查"),
    ]


# ---------------------------------------------------------------------------
# Shutdown hooks
# ---------------------------------------------------------------------------


async def _shutdown_rex_shared_state(app: FastAPI, bag: Any) -> None:
    state = getattr(bag, "rex_shared_state", None)
    try:
        if state is not None:
            await state.shutdown()
    finally:
        bag.rex_shared_state = None


async def _plugin_shutdown_hooks(app: FastAPI, bag: Any) -> None:
    reg = getattr(app.state, "plugin_registry", None)
    if reg is None:
        return
    await reg.run_shutdown(app=app, settings=bag.settings)


async def _unregister_plugin_dispatch_registries(app: FastAPI, bag: Any) -> None:
    from notifier.service.dispatch import unregister_plugin_parsers_and_handlers

    unregister_plugin_parsers_and_handlers(app)


async def _stop_services(app: FastAPI, bag: Any) -> None:
    sm = getattr(app.state, "service_manager", None)
    if sm is None:
        return
    await sm.stop_all()


async def _recent_store_stop_accepting(app: FastAPI, bag: Any) -> None:
    try:
        if bag.recent_store is not None:
            bag.recent_store.stop_accepting()
    except Exception as e:
        logger.warn_once(
            "⚠️ 非关键异常已忽略：最近入库记录：stop_accepting 失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", exc=e
        )


async def _stop_worker(app: FastAPI, bag: Any) -> None:
    worker = getattr(app.state, "notifier_worker", None) or getattr(bag, "worker", None)
    if worker is None:
        return
    try:
        await worker.stop()
    finally:
        from notifier.mediahelp_notify import clear_enqueue_func

        current_enqueue = getattr(worker, "enqueue", None)
        if current_enqueue is not None and not clear_enqueue_func(current_enqueue):
            if getattr(bag, "forward_bridge_enqueue", None) is not None:
                clear_enqueue_func(bag.forward_bridge_enqueue)
        bag.forward_bridge_enqueue = None


# docker-compose 的 stop_grace_period 是 60 秒：worker 排空 25 秒 + 这里 8 秒 + 后台任务 25 秒，留出余量。到点还没发完的组记死信。
_NOTIFIER_FLUSH_TIMEOUT_SEC = 8.0


async def _shutdown_netdisk_rapid_runtime(app: FastAPI, bag: Any) -> None:
    from tg_bot.features.rapid.service import set_rapid_facade_provider

    factory = getattr(bag, "netdisk_rapid_factory", None)
    runtime = getattr(app.state, "netdisk_rapid", None)
    try:
        if factory is not None:
            await factory.shutdown(app)
        elif runtime is not None:
            await runtime.shutdown()
    finally:
        set_rapid_facade_provider(None)


async def _shutdown_crawler_import_runtime(app: FastAPI, bag: Any) -> None:
    runtime = getattr(app.state, "crawler_import", None) or getattr(bag, "crawler_import", None)
    if runtime is not None:
        await runtime.shutdown()
    if getattr(app.state, "crawler_import", None) is runtime:
        delattr(app.state, "crawler_import")
    bag.crawler_import = None


async def _shutdown_dedup_ingest_monitor(app: FastAPI, bag: Any) -> None:
    """取消入库监控还在后台判重的事件，以及等 Emby 刮削完再查的重查。"""
    from services.dedup.services.ingest_monitor import shutdown_ingest_monitor
    from services.dedup.services.ingest_monitor_hook import shutdown_pending_events

    await shutdown_pending_events()
    await shutdown_ingest_monitor()


async def _shutdown_task_registry(app: FastAPI, bag: Any) -> None:
    tr = getattr(app.state, "task_registry", None)
    if tr is None:
        return
    try:
        await tr.shutdown(timeout=25)
    finally:
        from ports.task_registry import clear_task_registry

        clear_task_registry(tr)


async def _close_notifier(app: FastAPI, bag: Any) -> None:
    """把聚合器里还在等窗口的组发出去；必须在 worker 停止之后、task_registry 关闭之前。"""
    notifier = getattr(app.state, "notifier", None) or getattr(bag, "notifier", None)
    close = getattr(notifier, "aclose", None)
    if callable(close):
        await close(timeout=_NOTIFIER_FLUSH_TIMEOUT_SEC)


async def _close_recent_store(app: FastAPI, bag: Any) -> None:
    if bag.recent_store is None:
        return
    await bag.recent_store.close()


async def _close_http(app: FastAPI, bag: Any) -> None:
    from core.http import close_http_client

    await close_http_client()

    # Close shared MediaHelp http client (forward_bridge)
    try:
        from forward_bridge.http_client import close_client as close_mediahelp_client

        await close_mediahelp_client()
    except Exception:
        logger.warn_once(
            "⚠️ 非关键异常已忽略：mediahelp client close 失败（已忽略）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", exc_info=True
        )


async def _close_db_pools(app: FastAPI, bag: Any) -> None:
    from core.db.pool_manager import close_all_async_pools, close_all_pools

    close_all_pools(timeout=5.0)
    await close_all_async_pools(timeout=5.0)


async def _close_crawler_global_pool(app: FastAPI, bag: Any) -> None:
    from crawler.runtime import close_global_pool

    await close_global_pool(getattr(app, "state", None))


async def _clear_app_context(app: FastAPI, bag: Any) -> None:
    from ports.app_context import clear_ctx

    ctx = getattr(app.state, "ctx", None)
    if ctx is not None:
        clear_ctx(ctx)


async def _clear_settings_provider(app: FastAPI, bag: Any) -> None:
    from ports.settings_provider import clear_settings_provider

    clear_settings_provider(getattr(bag, "settings_provider", None))


async def _clear_share_resolver_ports(app: FastAPI, bag: Any) -> None:
    from application.usecases.share_resolver.port_registry import clear_ports

    clear_ports()


async def _clear_settings_singleton(app: FastAPI, bag: Any) -> None:
    from settings.runtime import set_settings

    set_settings(None)


async def _clear_telegram_port(app: FastAPI, bag: Any) -> None:
    from ports.tg_bot_api import clear_tg_bot_api

    clear_tg_bot_api(getattr(bag, "tg_bot_api", None))


def shutdown_hooks() -> List[Hook]:
    return [
        Hook("plugins: shutdown", _plugin_shutdown_hooks, critical=False),
        Hook("plugins: dispatch_registry", _unregister_plugin_dispatch_registries, critical=False),
        Hook("services: stop", _stop_services, critical=False),
        Hook(
            "rex_bridge: state stop",
            _shutdown_rex_shared_state,
            critical=False,
            when=lambda _app, bag: getattr(bag, "rex_shared_state", None) is not None,
            title="停止共享订阅状态",
        ),
        Hook("media_workflows: shutdown", _stop_media_workflows, critical=False, title="停止原生媒体工作流"),
        Hook("worker: stop", _stop_worker, critical=False),
        Hook("dedup_ingest_monitor: stop", _shutdown_dedup_ingest_monitor, critical=False, title="停止入库监控重查"),
        Hook("netdisk_rapid: shutdown", _shutdown_netdisk_rapid_runtime, critical=False, title="停止网盘秒传运行时"),
        Hook("crawler_import: shutdown", _shutdown_crawler_import_runtime, critical=False, title="停止爬虫导入运行时"),
        Hook("notifier: close", _close_notifier, critical=False, title="排空聚合通知"),
        Hook("recent_store: stop_accepting", _recent_store_stop_accepting, critical=False),
        Hook("task_registry: shutdown", _shutdown_task_registry, critical=False),
        Hook("recent_store: close", _close_recent_store, critical=False),
        Hook("http_client: close", _close_http, critical=False),
        Hook("crawler_db_pool: close", _close_crawler_global_pool, critical=False),
        Hook("db_pools: close", _close_db_pools, critical=False),
        Hook("app_context: clear", _clear_app_context, critical=False),
        Hook("settings_provider: clear", _clear_settings_provider, critical=False),
        Hook("share_resolver_ports: clear", _clear_share_resolver_ports, critical=False),
        Hook("settings: clear", _clear_settings_singleton, critical=False),
        Hook("telegram_api: clear", _clear_telegram_port, critical=False),
    ]
