from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI

import crawler.service as crawler_service_mod
from core.task_registry import TaskRegistry
from crawler.db.migrations import ensure_crawler_plan_keywords_column as ensure_runtime_keywords_column
from crawler.plans import store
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
async def test_update_plan_does_not_treat_string_false_as_true() -> None:
    class _Pool:
        def __init__(self) -> None:
            self.args = ()

        async def execute(self, _sql: str, *args):
            self.args = args

    pool = _Pool()

    await store.update_plan(pool, "plan-1", {"enabled": "false", "cron_enabled": "false"})

    assert pool.args == ("plan-1", False, False)


@pytest.mark.asyncio
async def test_ensure_default_plan_does_not_treat_string_false_as_true(monkeypatch: pytest.MonkeyPatch) -> None:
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
        defaults={"enabled": "false", "cron_enabled": "false"},
    )

    assert plan_id == "plan-1"
    assert captured["enabled"] is False
    assert captured["cron_enabled"] is False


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
async def test_runtime_bootstrap_lazy_init_does_not_expose_pool_when_migrations_fail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _Pool:
        def __init__(self) -> None:
            self.closed = False

        async def close(self) -> None:
            self.closed = True

    pool = _Pool()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    warned: list[tuple[str, dict[str, object]]] = []

    async def _create_sqlite_pool(_db_path: str, *, min_size: int, max_size: int):
        assert min_size == 1
        assert max_size == 4
        return pool

    async def _run_ddl(_pool, _ddl_path: Path) -> None:
        return None

    async def _boom(_pool) -> None:
        raise RuntimeError("crawler migrations boom")

    monkeypatch.setattr(runtime_bootstrap, "run_crawler_migrations", _boom)

    bootstrap = runtime_bootstrap.CrawlerRuntimeBootstrap(
        load_crawler_config=lambda: SimpleNamespace(db_path="/tmp/crawler.db"),
        get_settings=lambda: SimpleNamespace(APP_ROLE="all"),
        sqlite_unavailable_error_cls=RuntimeError,
        create_sqlite_pool=_create_sqlite_pool,
        run_ddl=_run_ddl,
        warn=lambda message, **kwargs: warned.append((message, kwargs)),
        ddl_path=Path("/tmp/ddl.sql"),
    )

    result = await bootstrap._lazy_init_pool(request=request)

    assert result is None
    assert getattr(request.app.state, "crawler_db_pool", None) is None
    assert pool.closed is True
    assert warned
    assert "crawler migrations boom" in str(warned[0][1].get("exc"))


@pytest.mark.asyncio
async def test_runtime_bootstrap_lazy_init_does_not_expose_pool_when_ddl_fails() -> None:
    class _Pool:
        def __init__(self) -> None:
            self.closed = False

        async def close(self) -> None:
            self.closed = True

    pool = _Pool()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    warned: list[tuple[str, dict[str, object]]] = []
    migration_calls: list[object] = []

    async def _create_sqlite_pool(_db_path: str, *, min_size: int, max_size: int):
        assert min_size == 1
        assert max_size == 4
        return pool

    async def _run_ddl(_pool, _ddl_path: Path) -> None:
        raise RuntimeError("ddl boom")

    async def _run_crawler_migrations(_pool) -> None:
        migration_calls.append(_pool)

    bootstrap = runtime_bootstrap.CrawlerRuntimeBootstrap(
        load_crawler_config=lambda: SimpleNamespace(db_path="/tmp/crawler.db"),
        get_settings=lambda: SimpleNamespace(APP_ROLE="all"),
        sqlite_unavailable_error_cls=RuntimeError,
        create_sqlite_pool=_create_sqlite_pool,
        run_ddl=_run_ddl,
        warn=lambda message, **kwargs: warned.append((message, kwargs)),
        ddl_path=Path("/tmp/ddl.sql"),
    )
    original = runtime_bootstrap.run_crawler_migrations
    runtime_bootstrap.run_crawler_migrations = _run_crawler_migrations
    try:
        result = await bootstrap._lazy_init_pool(request=request)
    finally:
        runtime_bootstrap.run_crawler_migrations = original

    assert result is None
    assert getattr(request.app.state, "crawler_db_pool", None) is None
    assert pool.closed is True
    assert migration_calls == []
    assert warned
    assert "ddl boom" in str(warned[0][1].get("exc"))


@pytest.mark.asyncio
async def test_runtime_bootstrap_get_pool_serializes_concurrent_cold_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _Pool:
        pass

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    created_pools: list[_Pool] = []
    ddl_calls: list[_Pool] = []
    migration_calls: list[_Pool] = []

    async def _create_sqlite_pool(_db_path: str, *, min_size: int, max_size: int):
        assert min_size == 1
        assert max_size == 4
        await asyncio.sleep(0)
        pool = _Pool()
        created_pools.append(pool)
        return pool

    async def _run_ddl(pool: _Pool, _ddl_path: Path) -> None:
        ddl_calls.append(pool)
        await asyncio.sleep(0)

    async def _run_crawler_migrations(pool: _Pool) -> None:
        migration_calls.append(pool)
        await asyncio.sleep(0.01)

    monkeypatch.setattr(runtime_bootstrap, "run_crawler_migrations", _run_crawler_migrations)

    bootstrap = runtime_bootstrap.CrawlerRuntimeBootstrap(
        load_crawler_config=lambda: SimpleNamespace(db_path="/tmp/crawler.db"),
        get_settings=lambda: SimpleNamespace(APP_ROLE="all"),
        sqlite_unavailable_error_cls=RuntimeError,
        create_sqlite_pool=_create_sqlite_pool,
        run_ddl=_run_ddl,
        warn=lambda _message, **_kwargs: None,
        ddl_path=Path("/tmp/ddl.sql"),
    )

    results = await asyncio.gather(
        bootstrap.get_pool(request=request),
        bootstrap.get_pool(request=request),
    )

    assert len(created_pools) == 1
    assert ddl_calls == created_pools
    assert migration_calls == created_pools
    assert results == [created_pools[0], created_pools[0]]
    assert request.app.state.crawler_db_pool is created_pools[0]


@pytest.mark.asyncio
async def test_crawler_service_start_does_not_expose_pool_when_ddl_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _Pool:
        async def close(self) -> None:
            return None

    pool = _Pool()

    async def _create_sqlite_pool(_db_path: str, *, min_size: int, max_size: int):
        assert min_size == 1
        assert max_size == 2
        return pool

    async def _run_ddl(_pool, _ddl_path) -> None:
        raise RuntimeError("ddl boom")

    async def _run_crawler_migrations(_pool) -> None:
        raise AssertionError("migrations should not run after ddl failure")

    monkeypatch.setattr(
        crawler_service_mod,
        "load_crawler_config",
        lambda: SimpleNamespace(
            enabled=True,
            db_path="/tmp/crawler.db",
            http_concurrency=1,
            offline_concurrency=1,
            poll_interval_ms=100,
            t66y_sections=[],
            x1080x_sections=[],
            x1080x_base_url="https://x1080x.example",
            x1080x_fid="1",
            x1080x_page_limit=1,
            web_access_enabled=False,
            web_access_timeout_s=5,
            web_access_max_attempts=1,
            web_access_session_ttl_s=30,
            web_access_preheat_enabled=False,
            web_access_preheat_interval_s=60,
            circuit_fail_threshold=3,
            circuit_cool_down_s=30,
            circuit_cool_down_jitter_s=0,
            network_user_agent="ua",
            network_proxy_url="",
            network_timeout_s=5,
            network_locale="zh-CN",
            network_timezone_id="Asia/Shanghai",
            browser_type="chromium",
            heartbeat_interval_s=30,
            job_stale_timeout_s=300,
            delivery_stale_timeout_s=300,
            reaper_interval_s=300,
            sehuatang_page_limit=1,
            sehuatang_discover_mode="stop_tid",
        ),
    )
    monkeypatch.setattr(crawler_service_mod, "create_sqlite_pool", _create_sqlite_pool)
    monkeypatch.setattr(crawler_service_mod, "run_ddl", _run_ddl)
    monkeypatch.setattr(crawler_service_mod, "run_crawler_migrations", _run_crawler_migrations, raising=False)

    app = FastAPI()
    service = crawler_service_mod.CrawlerService(app=app, registry=TaskRegistry())

    with pytest.raises(RuntimeError, match="ddl boom"):
        await service.start()

    assert service._pool is None
    assert getattr(app.state, "crawler_db_pool", None) is None


@pytest.mark.asyncio
async def test_crawler_service_start_does_not_expose_pool_when_migrations_fail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _Pool:
        async def close(self) -> None:
            return None

    pool = _Pool()

    async def _create_sqlite_pool(_db_path: str, *, min_size: int, max_size: int):
        assert min_size == 1
        assert max_size == 2
        return pool

    async def _run_ddl(_pool, _ddl_path) -> None:
        return None

    async def _run_crawler_migrations(_pool) -> None:
        raise RuntimeError("migration boom")

    monkeypatch.setattr(
        crawler_service_mod,
        "load_crawler_config",
        lambda: SimpleNamespace(
            enabled=True,
            db_path="/tmp/crawler.db",
            http_concurrency=1,
            offline_concurrency=1,
            poll_interval_ms=100,
            t66y_sections=[],
            x1080x_sections=[],
            x1080x_base_url="https://x1080x.example",
            x1080x_fid="1",
            x1080x_page_limit=1,
            web_access_enabled=False,
            web_access_timeout_s=5,
            web_access_max_attempts=1,
            web_access_session_ttl_s=30,
            web_access_preheat_enabled=False,
            web_access_preheat_interval_s=60,
            circuit_fail_threshold=3,
            circuit_cool_down_s=30,
            circuit_cool_down_jitter_s=0,
            network_user_agent="ua",
            network_proxy_url="",
            network_timeout_s=5,
            network_locale="zh-CN",
            network_timezone_id="Asia/Shanghai",
            browser_type="chromium",
            heartbeat_interval_s=30,
            job_stale_timeout_s=300,
            delivery_stale_timeout_s=300,
            reaper_interval_s=300,
            sehuatang_page_limit=1,
            sehuatang_discover_mode="stop_tid",
        ),
    )
    monkeypatch.setattr(crawler_service_mod, "create_sqlite_pool", _create_sqlite_pool)
    monkeypatch.setattr(crawler_service_mod, "run_ddl", _run_ddl)
    monkeypatch.setattr(crawler_service_mod, "run_crawler_migrations", _run_crawler_migrations, raising=False)

    app = FastAPI()
    service = crawler_service_mod.CrawlerService(app=app, registry=TaskRegistry())

    with pytest.raises(RuntimeError, match="migration boom"):
        await service.start()

    assert service._pool is None
    assert getattr(app.state, "crawler_db_pool", None) is None


@pytest.mark.asyncio
async def test_crawler_service_start_runs_runtime_migrations(monkeypatch: pytest.MonkeyPatch) -> None:
    created_tasks: list[str] = []
    pool = SimpleNamespace(migrated=False)

    class _Registry(TaskRegistry):
        async def create_task(self, coro, *, name: str):  # type: ignore[override]
            if not pool.migrated:
                coro.close()
                raise RuntimeError("migrations not run before task start")
            created_tasks.append(name)
            coro.close()
            return object()

    async def _create_sqlite_pool(_db_path: str, *, min_size: int, max_size: int):
        assert min_size == 1
        assert max_size == 2
        return pool

    async def _run_ddl(_pool, _ddl_path) -> None:
        return None

    async def _run_crawler_migrations(_pool) -> None:
        _pool.migrated = True

    monkeypatch.setattr(
        crawler_service_mod,
        "load_crawler_config",
        lambda: SimpleNamespace(
            enabled=True,
            db_path="/tmp/crawler.db",
            http_concurrency=1,
            offline_concurrency=1,
            poll_interval_ms=100,
            t66y_sections=[],
            x1080x_sections=[],
            x1080x_base_url="https://x1080x.example",
            x1080x_fid="1",
            x1080x_page_limit=1,
            web_access_enabled=False,
            web_access_timeout_s=5,
            web_access_max_attempts=1,
            web_access_session_ttl_s=30,
            web_access_preheat_enabled=False,
            web_access_preheat_interval_s=60,
            circuit_fail_threshold=3,
            circuit_cool_down_s=30,
            circuit_cool_down_jitter_s=0,
            network_user_agent="ua",
            network_proxy_url="",
            network_timeout_s=5,
            network_locale="zh-CN",
            network_timezone_id="Asia/Shanghai",
            browser_type="chromium",
            heartbeat_interval_s=30,
            job_stale_timeout_s=300,
            delivery_stale_timeout_s=300,
            reaper_interval_s=300,
            sehuatang_page_limit=1,
            sehuatang_discover_mode="stop_tid",
        ),
    )
    monkeypatch.setattr(crawler_service_mod, "create_sqlite_pool", _create_sqlite_pool)
    monkeypatch.setattr(crawler_service_mod, "run_ddl", _run_ddl)
    monkeypatch.setattr(crawler_service_mod, "run_crawler_migrations", _run_crawler_migrations, raising=False)
    monkeypatch.setattr(crawler_service_mod, "get_or_create_page_service", lambda _ctx: SimpleNamespace(close=None))
    monkeypatch.setattr(crawler_service_mod, "get_or_create_asset_service", lambda _ctx: SimpleNamespace(close=None))

    app = FastAPI()
    service = crawler_service_mod.CrawlerService(app=app, registry=_Registry())

    await service.start()

    assert pool.migrated is True
    assert getattr(app.state, "crawler_db_pool", None) is pool
    assert created_tasks
    assert "crawler_subscriptions" not in created_tasks


@pytest.mark.asyncio
async def test_crawler_service_stop_requests_shared_web_access_session_cleanup() -> None:
    close_calls: list[bool] = []
    asset_close_calls: list[bool] = []

    class _FakeWebAccessService:
        async def close(self, *, clear_sessions: bool = False) -> None:
            close_calls.append(bool(clear_sessions))

    class _FakeAssetService:
        async def close(self) -> None:
            asset_close_calls.append(True)

    class _Pool:
        def __init__(self) -> None:
            self.closed = False

        async def close(self) -> None:
            self.closed = True

    app = FastAPI()
    app.state.crawler_web_access_service = _FakeWebAccessService()
    app.state.crawler_asset_service = _FakeAssetService()

    pool = _Pool()
    service = crawler_service_mod.CrawlerService(app=app, registry=TaskRegistry())
    service._pool = pool

    await service.stop()

    assert close_calls == [True]
    assert asset_close_calls == [True]
    assert pool.closed is True


@pytest.mark.asyncio
async def test_crawler_service_stop_waits_for_background_tasks_before_closing_pool() -> None:
    order: list[str] = []
    task_started = asyncio.Event()

    class _Pool:
        async def close(self) -> None:
            order.append("pool-close")

    async def _background_loop() -> None:
        order.append("task-start")
        task_started.set()
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            order.append("task-cancelled")
            await asyncio.sleep(0)
            order.append("task-finished")
            raise

    app = FastAPI()
    service = crawler_service_mod.CrawlerService(app=app, registry=TaskRegistry())
    task = asyncio.create_task(_background_loop(), name="crawler-test-loop")
    service._tasks.append(task)
    service._pool = _Pool()

    await task_started.wait()
    await service.stop()

    assert task.cancelled()
    assert order == ["task-start", "task-cancelled", "task-finished", "pool-close"]
