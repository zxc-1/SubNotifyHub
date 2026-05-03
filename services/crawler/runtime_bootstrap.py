from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from fastapi import Request

from core.logging import get_biz_logger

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
    rows = await pool.fetchall("PRAGMA crawler.table_info('crawler_plans')")
    existing_columns = {str((row or {}).get("name") or "").strip().lower() for row in rows or []}
    if "keywords" in existing_columns:
        return
    await pool.execute("ALTER TABLE crawler.crawler_plans ADD COLUMN keywords TEXT NOT NULL DEFAULT '[]'")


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

    async def get_pool(self, *, request: Request) -> Any:
        pool = getattr(request.app.state, "crawler_db_pool", None)
        if pool is not None:
            return pool

        pool = await self._lazy_init_pool(request=request)
        if pool is not None:
            return pool

        raise CrawlerRuntimeNotReadyError(hint=self._build_not_ready_hint())

    async def _lazy_init_pool(self, *, request: Request) -> Any:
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

            await self._run_ddl_best_effort(pool)
            await _ensure_crawler_plan_keywords_column(pool)
            request.app.state.crawler_db_pool = pool
            return pool
        except Exception:
            return None

    async def _run_ddl_best_effort(self, pool: Any) -> None:
        try:
            await self.context.run_ddl(pool, self.context.ddl_path)
        except Exception as e:
            self.context.warn(
                "⚠️ crawler DDL 初始化失败（已忽略，部分功能可能不可用）。：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                建议="若需要订阅/投递/任务功能，请确保 SQLite 数据目录可写。",
                exc=e,
            )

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
