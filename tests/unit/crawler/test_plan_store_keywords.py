from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from crawler.plans import store
from crawler.runtime import _ensure_crawler_plan_keywords_column as ensure_runtime_keywords_column
from services.crawler import runtime_bootstrap


def test_norm_keywords_trims_dedupes_and_drops_empty() -> None:
    assert store._norm_keywords([" 中字 ", "", "无码", "中字", None, " 无码 "]) == ["中字", "无码"]


def test_norm_keywords_sorts_unordered_set_input_deterministically() -> None:
    assert store._norm_keywords({"无码", " 中字 ", ""}) == ["中字", "无码"]


@pytest.mark.asyncio
async def test_get_plan_reads_keywords_from_row_and_normalizes() -> None:
    class _Pool:
        async def fetchone_optional(self, *_args, **_kwargs):
            return {
                "id": "plan-1",
                "name": "默认计划",
                "enabled": True,
                "sources": "[]",
                "sections": "{}",
                "discover_mode": "stop_tid",
                "page_limit": 9,
                "cron_enabled": False,
                "cron_expr": "0 3 * * *",
                "keywords": '[" 中字 ", "", "无码", "中字"]',
                "last_run_at": None,
                "last_run_summary": "{}",
                "created_at": None,
                "updated_at": None,
            }

    plan = await store.get_plan(_Pool(), "plan-1")

    assert plan is not None
    assert plan["keywords"] == ["中字", "无码"]


@pytest.mark.asyncio
async def test_create_plan_writes_normalized_keywords() -> None:
    class _Pool:
        def __init__(self) -> None:
            self.sql = ""
            self.args = ()

        async def execute(self, sql: str, *args):
            self.sql = sql
            self.args = args

    pool = _Pool()

    await store.create_plan(
        pool,
        name="默认计划",
        enabled=True,
        sources=["sehuatang"],
        sections={},
        keywords=[" 中字 ", "", "无码", "中字"],
        discover_mode="stop_tid",
        page_limit=9,
        cron_enabled=False,
        cron_expr="0 3 * * *",
    )

    assert "keywords" in pool.sql
    assert pool.args[5] == ["中字", "无码"]


@pytest.mark.asyncio
async def test_update_plan_writes_normalized_keywords() -> None:
    class _Pool:
        def __init__(self) -> None:
            self.sql = ""
            self.args = ()

        async def execute(self, sql: str, *args):
            self.sql = sql
            self.args = args

    pool = _Pool()

    await store.update_plan(pool, "plan-1", {"keywords": [" 中字 ", "", "无码", "中字"]})

    assert "keywords=$2::jsonb" in pool.sql
    assert pool.args == ("plan-1", ["中字", "无码"])


@pytest.mark.asyncio
async def test_ensure_default_plan_passes_normalized_default_keywords_into_create_plan(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Pool:
        async def fetchone_optional(self, *_args, **_kwargs):
            return None

    captured: dict[str, object] = {}

    async def _create_plan(_pool, **kwargs):
        captured.update(kwargs)
        return "plan-1"

    monkeypatch.setattr(store, "create_plan", _create_plan)

    plan_id = await store.ensure_default_plan(
        _Pool(),
        name="默认计划",
        defaults={"keywords": [" 中字 ", "", "无码", "中字"]},
    )

    assert plan_id == "plan-1"
    assert captured["keywords"] == ["中字", "无码"]


@pytest.mark.asyncio
async def test_runtime_keywords_migration_adds_column_when_missing() -> None:
    class _Pool:
        def __init__(self) -> None:
            self.executed: list[str] = []

        async def fetchall(self, sql: str):
            assert sql == "PRAGMA crawler.table_info('crawler_plans')"
            return [{"name": "id"}, {"name": "name"}]

        async def execute(self, sql: str, *_args):
            self.executed.append(sql)

    pool = _Pool()

    await ensure_runtime_keywords_column(pool)

    assert pool.executed == ["ALTER TABLE crawler.crawler_plans ADD COLUMN keywords TEXT NOT NULL DEFAULT '[]'"]


@pytest.mark.asyncio
async def test_runtime_bootstrap_lazy_init_does_not_expose_pool_when_keywords_check_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pool = object()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))

    async def _create_sqlite_pool(_db_path: str, *, min_size: int, max_size: int):
        assert min_size == 1
        assert max_size == 4
        return pool

    async def _run_ddl(_pool, _ddl_path: Path) -> None:
        return None

    async def _boom(_pool) -> None:
        raise RuntimeError("keywords migration boom")

    monkeypatch.setattr(runtime_bootstrap, "_ensure_crawler_plan_keywords_column", _boom)

    bootstrap = runtime_bootstrap.CrawlerRuntimeBootstrap(
        load_crawler_config=lambda: SimpleNamespace(db_path="/tmp/crawler.db"),
        get_settings=lambda: SimpleNamespace(APP_ROLE="all"),
        sqlite_unavailable_error_cls=RuntimeError,
        create_sqlite_pool=_create_sqlite_pool,
        run_ddl=_run_ddl,
        warn=lambda *_args, **_kwargs: None,
        ddl_path=Path("/tmp/ddl.sql"),
    )

    result = await bootstrap._lazy_init_pool(request=request)

    assert result is None
    assert getattr(request.app.state, "crawler_db_pool", None) is None
