from __future__ import annotations

import asyncio
import weakref
from dataclasses import dataclass
from inspect import isawaitable
from pathlib import Path
from typing import Any, Protocol

from fastapi import Request

from core.logging import get_biz_logger
from crawler.db.migrations import ensure_crawler_plan_keywords_column, run_crawler_migrations

biz = get_biz_logger(__name__)


class LoadCrawlerConfigFn(Protocol):
    def __call__(self) -> Any: ...


class GetSettingsFn(Protocol):
    def __call__(self) -> Any: ...


class CreateSQLitePoolFn(Protocol):
    async def __call__(self, db_path: str, *, min_size: int, max_size: int) -> Any: ...


class RunDdlFn(Protocol):
    async def __call__(self, pool: Any, ddl_path: str | Path) -> None: ...


class WarnFn(Protocol):
    def __call__(self, message: str, **kwargs: Any) -> Any: ...


@dataclass(frozen=True, slots=True)
class CrawlerRuntimeBootstrapContext:
    load_crawler_config: LoadCrawlerConfigFn
    get_settings: GetSettingsFn
    sqlite_unavailable_error_cls: type[Exception]
    create_sqlite_pool: CreateSQLitePoolFn
    run_ddl: RunDdlFn
    warn: WarnFn
    ddl_path: Path


class CrawlerRuntimeNotReadyError(RuntimeError):
    def __init__(self, *, hint: dict[str, Any]) -> None:
        super().__init__("crawler DB pool not ready")
        self.hint = hint


async def _ensure_crawler_plan_keywords_column(pool: Any) -> None:
    await ensure_crawler_plan_keywords_column(pool)


class CrawlerRuntimeBootstrap:
    """收口 crawler runtime 的 pool bootstrap / 自检提示。"""

    def __init__(
        self,
        *,
        load_crawler_config: LoadCrawlerConfigFn,
        get_settings: GetSettingsFn,
        sqlite_unavailable_error_cls: type[Exception],
        create_sqlite_pool: CreateSQLitePoolFn,
        run_ddl: RunDdlFn,
        warn: WarnFn,
        ddl_path: Path,
    ) -> None:
        self.context = CrawlerRuntimeBootstrapContext(
            load_crawler_config=load_crawler_config,
            get_settings=get_settings,
            sqlite_unavailable_error_cls=sqlite_unavailable_error_cls,
            create_sqlite_pool=create_sqlite_pool,
            run_ddl=run_ddl,
            warn=warn,
            ddl_path=ddl_path,
        )

    def _get_init_lock(self, *, request: Request) -> asyncio.Lock:
        state = request.app.state
        loop = asyncio.get_running_loop()
        locks = getattr(state, "_crawler_db_pool_init_locks", None)
        if not isinstance(locks, weakref.WeakKeyDictionary):
            locks = weakref.WeakKeyDictionary()
            state._crawler_db_pool_init_locks = locks
        lock = locks.get(loop)
        if lock is None:
            lock = asyncio.Lock()
            locks[loop] = lock
        return lock

    async def get_pool(self, *, request: Request) -> Any:
        pool = getattr(request.app.state, "crawler_db_pool", None)
        if pool is not None:
            return pool

        pool = await self._lazy_init_pool(request=request)
        if pool is not None:
            return pool

        raise CrawlerRuntimeNotReadyError(hint=self._build_not_ready_hint())

    async def _lazy_init_pool(self, *, request: Request) -> Any:
        async with self._get_init_lock(request=request):
            pool = getattr(request.app.state, "crawler_db_pool", None)
            if pool is not None:
                return pool
            return await self._lazy_init_pool_unlocked(request=request)

    async def _lazy_init_pool_unlocked(self, *, request: Request) -> Any:
        pool = None
        try:
            cfg = self.context.load_crawler_config()
            db_path = str(getattr(cfg, "db_path", "") or "").strip()
            if not db_path:
                return None

            try:
                pool = await self.context.create_sqlite_pool(db_path, min_size=1, max_size=4)
            except self.context.sqlite_unavailable_error_cls:
                return None

            ddl_ok = await self._run_ddl_best_effort(pool)
            if not ddl_ok:
                await self._close_pool_after_init_failure(pool)
                return None
            try:
                await run_crawler_migrations(pool)
            except Exception as exc:
                self.context.warn(
                    "⚠️ crawler migration 初始化失败：本次不会暴露未完成 schema 的连接池。请检查迁移状态。",
                    建议="请检查 SQLite 文件权限、schema 版本以及 detail_fetch_attempts / crawler_plans 的迁移状态。",
                    exc=exc,
                )
                await self._close_pool_after_init_failure(pool)
                return None
            request.app.state.crawler_db_pool = pool
            return pool
        except Exception:
            if pool is not None:
                await self._close_pool_after_init_failure(pool)
            return None

    async def _close_pool_after_init_failure(self, pool: Any) -> None:
        close = getattr(pool, "close", None)
        if close is None:
            return
        try:
            result = close()
            if isawaitable(result):
                await result
        except Exception as exc:
            self.context.warn(
                "⚠️ crawler DB pool 初始化失败后的连接池关闭失败：已记录异常详情。请检查连接池状态。",
                建议="请检查 SQLite 连接池实现和文件句柄状态。",
                exc=exc,
            )

    async def _run_ddl_best_effort(self, pool: Any) -> bool:
        try:
            await self.context.run_ddl(pool, self.context.ddl_path)
            return True
        except Exception as e:
            self.context.warn(
                "⚠️ crawler DDL 初始化失败：本次不会暴露未完成 schema 的连接池。请检查 SQLite 目录写权限。",
                建议="若需要订阅/投递/任务功能，请确保 SQLite 数据目录可写。",
                exc=e,
            )
            return False

    def _build_not_ready_hint(self) -> dict[str, Any]:
        try:
            settings = self.context.get_settings()
            cfg = self.context.load_crawler_config()
            return {
                "APP_ROLE": str(getattr(settings, "APP_ROLE", "") or ""),
                "CRAWLER_ENABLED": bool(getattr(cfg, "enabled", False)),
                "CRAWLER_DB_PATH_set": bool(str(getattr(cfg, "db_path", "") or "").strip()),
                "tip": "确保 APP_ROLE=all/worker 且 CRAWLER_DB_PATH 指向可写 SQLite 文件；否则 crawler 无法创建连接池。",
            }
        except Exception as e:
            self.context.warn(
                "⚠️ crawler DB pool 未就绪：无法读取详细自检信息。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                建议="请检查是否启动了 worker 角色，以及 CRAWLER_DB_PATH / SQLite 文件权限是否可用。",
                exc=e,
            )
            return {"tip": "crawler DB pool 未就绪：请检查是否启动了 worker 角色，以及 CRAWLER_DB_PATH / SQLite 文件权限是否可用。"}


def build_crawler_runtime_bootstrap() -> CrawlerRuntimeBootstrap:
    from crawler.config import load_crawler_config
    from crawler.db.sqlite import SQLiteUnavailable, create_sqlite_pool, run_ddl
    from settings.runtime import get_settings

    ddl_path = Path(__file__).resolve().parents[2] / "crawler" / "db" / "ddl_sqlite.sql"
    return CrawlerRuntimeBootstrap(
        load_crawler_config=load_crawler_config,
        get_settings=get_settings,
        sqlite_unavailable_error_cls=SQLiteUnavailable,
        create_sqlite_pool=create_sqlite_pool,
        run_ddl=run_ddl,
        warn=biz.warn,
        ddl_path=ddl_path,
    )
