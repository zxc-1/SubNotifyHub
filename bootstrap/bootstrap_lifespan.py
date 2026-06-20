"""FastAPI lifespan (startup/shutdown).

This module used to be a "god function" that imported almost everything and
swallowed many exceptions. We now run a small set of explicit hooks with a clear
failure policy:

- Critical hooks fail-fast and abort startup.
- Optional hooks are allowed to degrade, but are never silent.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI

from core.logging import get_biz_logger_adapter

from .hooks import run_hooks
from .lifecycle_hooks import build_bag, shutdown_hooks, startup_hooks

logger = get_biz_logger_adapter("emby_notifier.bootstrap")


def build_lifespan(
    *,
    settings: Any,
    poster_cache_dir,
    recent_store_path,
    store_max: int,
    display_max: int,
    api_max: int,
    settings_provider: Any = None,
):
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # ---- startup ----
        bag = build_bag(
            settings=settings,
            poster_cache_dir=poster_cache_dir,
            recent_store_path=recent_store_path,
            store_max=store_max,
            display_max=display_max,
            api_max=api_max,
            settings_provider=settings_provider,
        )

        # Expose for debugging/health endpoints.
        try:
            app.state.bootstrap_bag = bag
        except Exception:
            # Best-effort: do not break startup if readiness snapshot fails.
            logger.warn_once(
                "⚠️ 启动状态记录失败：无法写入 ready_at 信息（已忽略）。建议：检查系统时间/权限/状态对象是否被覆盖。",
                key="bootstrap.ready_at.snapshot",
                exc_info=True,
                step="bootstrap",
                phase="start",
            )

        try:
            app.state.startup_report = {
                "ok": True,
                "started_at": datetime.now(timezone.utc).isoformat(),
                "hooks": [],
            }
        except Exception as exc:
            logger.warn_once(
                "⚠️ 启动报告初始化失败：已忽略（不影响继续启动）。建议：检查 app.state 是否可写。",
                exc=exc,
            )

        logger.run("startup", step="bootstrap", phase="start")
        try:
            await run_hooks(app, bag, startup_hooks(), phase="startup")
        except Exception:
            logger.warn(
                "⚠️ 启动阶段执行 hooks 异常：将尝试清理已初始化资源后继续抛出原始错误。建议查看 startup traceback 并修复对应 hook。",
                exc_info=True,
                step="bootstrap",
                phase="startup",
            )
            try:
                await run_hooks(app, bag, shutdown_hooks(), phase="shutdown")
            except Exception:
                logger.warn(
                    "⚠️ 启动失败后的清理 hooks 异常：已忽略以保留原始启动错误。建议查看 shutdown traceback 并修复对应 hook。",
                    exc_info=True,
                    step="bootstrap",
                    phase="startup_cleanup",
                )
            raise
        logger.ok("✅ 启动完成：服务已就绪。无需操作。", step="bootstrap", phase="done")

        try:
            rep = getattr(app.state, "startup_report", None)
            if isinstance(rep, dict):
                rep["ready_at"] = datetime.now(timezone.utc).isoformat()
                rep.setdefault("ok", True)
        except Exception as exc:
            logger.warn_once(
                "⚠️ 启动报告 ready_at 写入失败：已忽略（不影响服务可用）。建议：检查 app.state.startup_report 结构。",
                exc=exc,
            )

        try:
            yield
        finally:
            # ---- shutdown ----
            logger.run("shutdown", step="bootstrap", phase="stop")
            try:
                await run_hooks(app, bag, shutdown_hooks(), phase="shutdown")
            except Exception:
                # Shutdown must be best-effort; keep process exit graceful.
                logger.warn(
                    "⚠️ 关闭阶段执行 hooks 异常：已忽略以保证进程正常退出。建议：查看 traceback 并修复对应 shutdown hook。",
                    exc_info=True,
                    step="bootstrap",
                    phase="stop",
                )
            logger.ok("✅ 停止完成：资源已释放。无需操作。", step="bootstrap", phase="done")

    return lifespan
