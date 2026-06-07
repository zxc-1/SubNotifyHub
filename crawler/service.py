from __future__ import annotations

import asyncio
import os
import socket
from typing import Any, Optional

from fastapi import FastAPI

from core.data_paths import resolve_file_with_data_fallback
from core.env_utils import env_bool, env_int, env_str
from core.logging import get_biz_logger
from core.suppress import suppress
from core.task_registry import TaskRegistry
from crawler.config import load_crawler_config
from crawler.db.migrations import run_crawler_migrations
from crawler.db.sqlite import SQLitePool, SQLiteUnavailable, create_sqlite_pool, run_ddl
from crawler.queue.reaper import reaper_loop
from crawler.scheduler.planner import planner_loop
from crawler.service_loops import (
    run_115_poll_loop,
    run_cd2_poll_loop,
    run_deliver_115_loop,
    run_deliver_cd2_loop,
    run_worker_loop,
)
from crawler.subscriptions.loop import subscription_loop
from web_access.asset_service import get_or_create_asset_service
from web_access.service import get_or_create_page_service

biz = get_biz_logger(__name__)


_LOG_DB_UNAVAILABLE = "⚠️ NSFW 采集服务未启动：SQLite 数据库不可用，将跳过启动。请检查 CRAWLER_DB_PATH 和目录写权限。"

_LOG_WORKER_LOOP_ERROR = "⚠️ Worker 循环异常：执行过程中发生未捕获错误（已忽略，将继续轮询）。"

_LOG_JOB_FAILED = "⚠️ NSFW 任务执行失败：已记录失败并将按退避策略自动重试。"

_LOG_JOB_DONE = "✅ NSFW 任务执行完成"


def _default_cover_dir() -> str:
    resolved, _used_fallback = resolve_file_with_data_fallback("data/crawler/covers", fallback_name="crawler/covers", managed_prefix="/data")
    return str(resolved)


class CrawlerService:
    name = "crawler"

    def __init__(self, *, app: FastAPI, registry: TaskRegistry):
        self.app = app
        self.registry = registry
        self._stop_event = asyncio.Event()
        self._pool: Optional[SQLitePool] = None
        self._worker_id = f"{socket.gethostname()}:{os.getpid()}"
        self._tasks: list[asyncio.Task] = []

    async def _init_db_pool(self, cfg: Any) -> Any | None:
        """Initialize database pool and run migrations."""
        try:
            pool = await create_sqlite_pool(cfg.db_path, min_size=1, max_size=max(2, cfg.http_concurrency))
        except SQLiteUnavailable as e:
            biz.warn(
                _LOG_DB_UNAVAILABLE,
                原因=str(e),
                建议="确认 CRAWLER_DB_PATH 指向可写目录，并检查 SQLite 文件权限。",
                exc=e,
            )
            return None

        try:
            ddl_path = os.path.join(os.path.dirname(__file__), "db", "ddl_sqlite.sql")
            await run_ddl(pool, ddl_path)
            await run_crawler_migrations(pool)
        except Exception:
            try:
                await pool.close()
            except Exception as e:
                suppress(site="crawler/service:close_pool_after_init_failure", exc=e, logger=biz, fallback=None)
            raise

        self._pool = pool
        try:
            self.app.state.crawler_db_pool = pool
        except Exception as e:
            suppress(site="crawler/service:expose_db_pool", exc=e, logger=biz, fallback=None)

        return pool

    def _wire_websocket(self) -> None:
        """Wire WebSocket real-time push for crawler run status changes."""
        try:
            from crawler.websocket_wiring import wire_crawler_realtime_push

            wire_crawler_realtime_push()
        except Exception as e:
            suppress(site="crawler/service:wire_websocket", exc=e, logger=biz, fallback=None)

    def _build_context(self, cfg: Any) -> dict[str, Any]:
        """Build runtime context from config and environment."""
        return {
            "_crawler_service": self,
            "t66y_sections": cfg.t66y_sections,
            "x1080x_sections": cfg.x1080x_sections,
            "x1080x_base_url": cfg.x1080x_base_url,
            "x1080x_fid": cfg.x1080x_fid,
            "x1080x_page_limit": cfg.x1080x_page_limit,
            "web_access_enabled": bool(cfg.web_access_enabled),
            "web_access_timeout_s": float(cfg.web_access_timeout_s),
            "web_access_max_attempts": int(cfg.web_access_max_attempts),
            "web_access_session_ttl_s": float(cfg.web_access_session_ttl_s),
            "web_access_preheat_enabled": bool(cfg.web_access_preheat_enabled),
            "web_access_preheat_interval_s": float(cfg.web_access_preheat_interval_s),
            "crawler_circuit_fail_threshold": int(cfg.circuit_fail_threshold),
            "crawler_circuit_cool_down_s": float(cfg.circuit_cool_down_s),
            "crawler_circuit_cool_down_jitter_s": float(cfg.circuit_cool_down_jitter_s),
            "deliver_save_path_115": env_str("CRAWLER_DELIVER_SAVE_PATH_115", "").strip(),
            "deliver_save_path_cd2": env_str("CRAWLER_DELIVER_SAVE_PATH_CD2", "").strip(),
            "sehuatang_domain": env_str("CRAWLER_SEHUATANG_DOMAIN", "https://sehuatang.org").strip(),
            "sehuatang_section_map": {},
            "t66y_base_url": env_str("CRAWLER_T66Y_BASE_URL", "https://t66y.com").strip(),
            "cover_download_enabled": env_bool("CRAWLER_COVER_DOWNLOAD", True),
            "cover_dir": env_str("CRAWLER_COVER_DIR", _default_cover_dir()),
            "network_user_agent": cfg.network_user_agent,
            "network_proxy_url": cfg.network_proxy_url,
            "network_timeout_s": int(cfg.network_timeout_s),
            "network_locale": cfg.network_locale,
            "network_timezone_id": cfg.network_timezone_id,
            "browser_type": cfg.browser_type,
            "heartbeat_interval_s": int(cfg.heartbeat_interval_s),
            "job_stale_timeout_s": int(cfg.job_stale_timeout_s),
            "delivery_stale_timeout_s": int(cfg.delivery_stale_timeout_s),
            "reaper_interval_s": int(cfg.reaper_interval_s),
            "sehuatang_page_limit": int(cfg.sehuatang_page_limit),
            "sehuatang_discover_mode": str(cfg.sehuatang_discover_mode or "").strip() or "stop_tid",
        }

    def _init_services(self, ctx: dict[str, Any]) -> None:
        """Initialize and expose web access and asset services."""
        web_access_service = get_or_create_page_service(ctx)
        asset_service = get_or_create_asset_service(ctx)
        try:
            self.app.state.crawler_web_access_service = web_access_service
        except Exception as e:
            suppress(site="crawler/service:expose_web_access_service", exc=e, logger=biz, fallback=None)
        try:
            self.app.state.crawler_asset_service = asset_service
        except Exception as e:
            suppress(site="crawler/service:expose_asset_service", exc=e, logger=biz, fallback=None)

    async def _start_background_loops(self, pool: Any, cfg: Any, ctx: dict[str, Any]) -> None:
        """Start all background loops (planner, subscriptions, reaper, workers, pollers)."""
        # Planner
        self._tasks.append(
            await self.registry.create_task(
                planner_loop(pool, cfg, ctx, stop_event=self._stop_event),
                name="crawler_planner",
            )
        )

        # Subscription scanner
        subs_cron = env_str("CRAWLER_SUBS_CRON", "*/2 * * * *").strip()
        self._tasks.append(
            await self.registry.create_task(
                subscription_loop(pool, cron_expr=subs_cron, stop_event=self._stop_event),
                name="crawler_subscriptions",
            )
        )

        # Reaper
        self._tasks.append(
            await self.registry.create_task(
                reaper_loop(pool, stop_event=self._stop_event),
                name="crawler_reaper",
            )
        )

        # HTTP workers
        for i in range(cfg.http_concurrency):
            self._tasks.append(
                await self.registry.create_task(
                    self._worker_loop(pool, queue="http", ctx=ctx, poll_interval_ms=cfg.poll_interval_ms),
                    name=f"crawler_http_{i}",
                )
            )

        # Delivery workers (115)
        for i in range(cfg.offline_concurrency):
            self._tasks.append(
                await self.registry.create_task(
                    self._deliver_115_loop(pool, poll_interval_ms=cfg.poll_interval_ms),
                    name=f"crawler_deliver_115_{i}",
                )
            )

        # Delivery workers (CD2)
        cd2_workers = max(1, env_int("CRAWLER_CD2_CONCURRENCY", 1, min_value=1))
        for i in range(cd2_workers):
            self._tasks.append(
                await self.registry.create_task(
                    self._deliver_cd2_loop(pool, poll_interval_ms=cfg.poll_interval_ms),
                    name=f"crawler_deliver_cd2_{i}",
                )
            )

        # Status pollers
        self._tasks.append(
            await self.registry.create_task(
                self._cd2_poll_loop(pool, poll_interval_ms=cfg.poll_interval_ms),
                name="crawler_cd2_poll",
            )
        )
        self._tasks.append(
            await self.registry.create_task(
                self._115_poll_loop(pool, poll_interval_ms=cfg.poll_interval_ms),
                name="crawler_115_poll",
            )
        )

    async def start(self) -> None:
        cfg = load_crawler_config()
        if not cfg.enabled:
            return

        pool = await self._init_db_pool(cfg)
        if pool is None:
            return

        self._wire_websocket()
        ctx = self._build_context(cfg)
        self._init_services(ctx)
        await self._start_background_loops(pool, cfg, ctx)

        biz.ok(
            "✅ NSFW 采集服务启动完成：已进入待命状态（仅两种触发：UI 立即执行 / cron）。",
            工作进程=self._worker_id,
            HTTP并发=cfg.http_concurrency,
            浏览器并发=0,
            投递并发=cfg.offline_concurrency,
        )

    async def stop(self) -> None:
        self._stop_event.set()
        await self._stop_background_loops()
        try:
            web_access_service = getattr(self.app.state, "crawler_web_access_service", None)
            if web_access_service is not None and hasattr(web_access_service, "close"):
                await web_access_service.close(clear_sessions=True)
        except Exception as e:
            suppress(site="crawler/service:close_web_access_service", exc=e, logger=biz, fallback=None)
        try:
            asset_service = getattr(self.app.state, "crawler_asset_service", None)
            if asset_service is not None and hasattr(asset_service, "close"):
                await asset_service.close()
        except Exception as e:
            suppress(site="crawler/service:close_asset_service", exc=e, logger=biz, fallback=None)
        if self._pool:
            await self._pool.close()
            self._pool = None
        biz.ok("✅ NSFW 采集服务已停止：不再执行采集/投递任务。")

    async def _stop_background_loops(self, *, timeout: float = 10.0) -> None:
        tasks = [task for task in self._tasks if not task.done()]
        if not tasks:
            self._tasks.clear()
            return

        for task in tasks:
            task.cancel()

        try:
            await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), timeout=timeout)
        except asyncio.TimeoutError as exc:
            suppress(site="crawler/service:stop_background_loops_timeout", exc=exc, logger=biz, fallback=None)
        finally:
            self._tasks.clear()

    async def _worker_loop(self, pool: SQLitePool, *, queue: str, ctx: dict[str, Any], poll_interval_ms: int) -> None:
        await run_worker_loop(
            stop_event=self._stop_event,
            worker_id=self._worker_id,
            pool=pool,
            queue=queue,
            ctx=ctx,
            poll_interval_ms=poll_interval_ms,
            logger=biz,
        )

    async def _deliver_115_loop(self, pool: SQLitePool, *, poll_interval_ms: int) -> None:
        await run_deliver_115_loop(
            stop_event=self._stop_event,
            worker_id=self._worker_id,
            pool=pool,
            poll_interval_ms=poll_interval_ms,
            logger=biz,
        )

    async def _deliver_cd2_loop(self, pool: SQLitePool, *, poll_interval_ms: int) -> None:
        await run_deliver_cd2_loop(
            stop_event=self._stop_event,
            worker_id=self._worker_id,
            pool=pool,
            poll_interval_ms=poll_interval_ms,
            logger=biz,
        )

    async def _cd2_poll_loop(self, pool: SQLitePool, *, poll_interval_ms: int) -> None:
        await run_cd2_poll_loop(
            stop_event=self._stop_event,
            pool=pool,
            poll_interval_ms=poll_interval_ms,
            logger=biz,
        )

    async def _115_poll_loop(self, pool: SQLitePool, *, poll_interval_ms: int) -> None:
        await run_115_poll_loop(
            stop_event=self._stop_event,
            pool=pool,
            poll_interval_ms=poll_interval_ms,
            logger=biz,
        )
