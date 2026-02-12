from __future__ import annotations
from core.task_registry import create_task_logged

import asyncio
from typing import Any, Iterable, List, Optional

from core.logging import get_biz_logger_adapter, get_trace_id

# Heavy business dependencies live here (services layer), NOT in admin routes.
from ports.settings_provider import get_settings
from notifier.dedup import Deduper
from notifier.mediahelp_notify import set_enqueue_func
from notifier.notifier_factory import build_base_notifier, build_notifier
from notifier.hooked_notifier import HookedNotifier
from notifier.worker import NotificationWorker


_logger = get_biz_logger_adapter("emby_notifier.runtime")


async def stop_task(task: asyncio.Task, *, timeout: float = 5.0, log: Any = None) -> None:
    """Best-effort stop of a background task."""
    log = log or _logger
    try:
        await asyncio.wait_for(task, timeout=timeout)
        return
    except asyncio.TimeoutError:
        pass
    except Exception:
        # Task failed quickly; still treat as stopped.
        log.detail("stop_task: task finished with error (ignored)", exc_info=True, trace_id=get_trace_id())
        return

    try:
        task.cancel()
    except Exception:
        log.fail("stop_task: cancel failed", exc_info=True, trace_id=get_trace_id())
        return

    try:
        await asyncio.wait_for(task, timeout=1.0)
    except Exception:
        # Best-effort.
        log.detail("stop_task: cancel wait failed (ignored)", exc_info=True, trace_id=get_trace_id())


async def apply_tg_polling(app: Any, changed_keys: List[str], *, log: Any = None) -> None:
    """Start/stop TG polling mode immediately after settings are saved.

    This solves the "save but not effective until restart" problem when the app
    boots without TG_BOT_TOKEN and later the user configures it from admin UI.
    """
    log = log or _logger
    try:
        s = get_settings()
        desired = (
            bool(getattr(s, "TG_BOT_INBOUND_ENABLED", False))
            and str(getattr(s, "TG_BOT_MODE", "") or "").lower() == "polling"
            and bool(str(getattr(s, "TG_BOT_TOKEN", "") or "").strip())
        )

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
                log.run("stop polling", phase="tg_poll", step="stop", trace_id=get_trace_id())
                try:
                    if stop_evt is not None:
                        stop_evt.set()
                except Exception:
                    log.detail("tg_poll: stop event set failed (ignored)", exc_info=True, trace_id=get_trace_id())

                await stop_task(task, log=log)
                app.state.tg_poll_task = None
                app.state.tg_poll_stop = None
                log.ok("stopped", phase="tg_poll", step="stop", trace_id=get_trace_id())
            return

        # desired
        if running and not need_restart:
            return

        if running:
            log.run("restart polling", phase="tg_poll", step="restart", trace_id=get_trace_id())
            try:
                if stop_evt is not None:
                    stop_evt.set()
            except (RuntimeError, AttributeError) as e:
                log.detail(f"tg_poll: stop event set failed (ignored) - {type(e).__name__}", trace_id=get_trace_id())
            await stop_task(task, log=log)
        else:
            log.run("start polling", phase="tg_poll", step="start", trace_id=get_trace_id())

        from tg_bot.infra.polling import run_polling  # local import to avoid import-time side effects

        stop_evt = asyncio.Event()
        app.state.tg_poll_stop = stop_evt
        app.state.tg_poll_task = create_task_logged(run_polling(stop_evt), name="tg_polling", log=log)
        log.ok("running", phase="tg_poll", step="start", trace_id=get_trace_id())
    except (ImportError, RuntimeError, ValueError) as e:
        log.warning(f"应用 TG 轮询状态失败 - 原因={type(e).__name__}", trace_id=get_trace_id())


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
                log.detail("expose_ctx 不可用（已忽略）", trace_id=get_trace_id())
    except (ImportError, RuntimeError, ValueError):
        log.warning("重建通知器失败", exc_info=True, trace_id=get_trace_id())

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
                    log.detail("expose_ctx 不可用（已忽略）", trace_id=get_trace_id())
        except (ImportError, RuntimeError, ValueError):
            log.warning("重建去重器失败", exc_info=True, trace_id=get_trace_id())

    # worker: restart if queue/concurrency changes
    if any(k in changed_keys for k in ("NOTIFIER_MAX_QUEUE_SIZE", "NOTIFIER_WORKER_CONCURRENCY")):
        worker: Optional[NotificationWorker] = getattr(app.state, "notifier_worker", None)
        handler = getattr(app.state, "notifier_handler", None)
        if handler is None:
            log.warning("通知处理器未就绪，已跳过 worker 重启", trace_id=get_trace_id())
        else:
            if worker is not None:
                try:
                    await worker.stop()
                except (RuntimeError, ValueError):
                    log.warning("停止旧 worker 失败", exc_info=True, trace_id=get_trace_id())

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
                        log.detail("expose_ctx 不可用（已忽略）", trace_id=get_trace_id())
                set_enqueue_func(new_worker.enqueue)
            except (ImportError, RuntimeError, ValueError):
                log.warning("启动新 worker 失败", exc_info=True, trace_id=get_trace_id())

    # TG bot polling: start/stop without restart
    await apply_tg_polling(app, changed_keys, log=log)

    # Forward-bridge runtime token sync
    try:
        tok = str(getattr(current_settings, "MEDIAHELP_TOKEN", "") or "").strip()
        if tok and any(k in changed_keys for k in ("MEDIAHELP_TOKEN", "MEDIAHELP_BASE")):
            from forward_bridge.http_client import set_mediahelp_token
            await asyncio.to_thread(set_mediahelp_token, tok, persist=False, source="admin_settings")
    except Exception:
        log.detail("无法 sync mediahelp token to runtime", exc_info=True, trace_id=get_trace_id())
