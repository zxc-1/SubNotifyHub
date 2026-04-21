from __future__ import annotations

import asyncio
import types
from types import SimpleNamespace

import pytest


def _patch_public_runtime_boundary(monkeypatch, *, read_overrides=lambda: {}) -> None:
    from services.crawler import usecases as uc_mod

    monkeypatch.setattr(
        uc_mod,
        "overrides_store",
        lambda: SimpleNamespace(
            read=read_overrides,
            write=lambda _payload: None,
            deep_merge=lambda base, patch: {**base, **patch},
            sanitize_ui_config_tree=lambda cfg: cfg,
            default_config_from_env=lambda: {},
            build_ui_config=lambda: {},
        ),
    )


def test_crawler_list_runs_does_not_import_missing_ensure_pool(monkeypatch):
    asyncio.run(_test_crawler_list_runs_does_not_import_missing_ensure_pool(monkeypatch))


async def _test_crawler_list_runs_does_not_import_missing_ensure_pool(monkeypatch):
    """Regression: /admin/crawler/runs used to crash because it imported ensure_pool from wrong module."""

    from services.crawler import usecases as uc_mod
    from services.crawler.usecases import CrawlerAdminUsecase

    # Dummy request
    req = types.SimpleNamespace(app=types.SimpleNamespace(state=types.SimpleNamespace()))
    uc = CrawlerAdminUsecase(request=req)

    async def fake_get_pool(_request):
        return object()

    async def fake_list_runs(_pool, *, plan_id=None, limit=50, offset=0):
        assert limit == 50
        assert offset == 0
        return []

    monkeypatch.setattr(uc_mod, "_get_pool", fake_get_pool)

    import crawler.runs.store as runs_store

    monkeypatch.setattr(runs_store, "list_runs", fake_list_runs)

    r = await uc.list_runs(plan_id=None, limit=50, offset=0)
    assert r["ok"] is True
    assert r["data"]["runs"] == []


def test_crawler_get_run_returns_404_when_missing(monkeypatch):
    asyncio.run(_test_crawler_get_run_returns_404_when_missing(monkeypatch))


async def _test_crawler_get_run_returns_404_when_missing(monkeypatch):
    from fastapi import HTTPException

    from services.crawler import usecases as uc_mod
    from services.crawler.usecases import CrawlerAdminUsecase

    req = types.SimpleNamespace(app=types.SimpleNamespace(state=types.SimpleNamespace()))
    uc = CrawlerAdminUsecase(request=req)

    async def fake_get_pool(_request):
        return object()

    async def fake_get_run(_pool, run_id):
        assert run_id == "r1"
        return None

    monkeypatch.setattr(uc_mod, "_get_pool", fake_get_pool)

    import crawler.runs.store as runs_store

    monkeypatch.setattr(runs_store, "get_run", fake_get_run)

    with pytest.raises(HTTPException) as ei:
        await uc.get_run(run_id="r1")
    assert ei.value.status_code == 404


def test_crawler_list_run_jobs_happy_path(monkeypatch):
    asyncio.run(_test_crawler_list_run_jobs_happy_path(monkeypatch))


async def _test_crawler_list_run_jobs_happy_path(monkeypatch):
    from services.crawler import usecases as uc_mod
    from services.crawler.usecases import CrawlerAdminUsecase

    req = types.SimpleNamespace(app=types.SimpleNamespace(state=types.SimpleNamespace()))
    uc = CrawlerAdminUsecase(request=req)

    async def fake_get_pool(_request):
        return object()

    async def fake_list_run_jobs(_pool, *, run_id, limit=200, offset=0):
        assert run_id == "r2"
        return [{"id": "j1"}, {"id": "j2"}]

    monkeypatch.setattr(uc_mod, "_get_pool", fake_get_pool)

    import crawler.runs.store as runs_store

    monkeypatch.setattr(runs_store, "list_run_jobs", fake_list_run_jobs)

    r = await uc.list_run_jobs(run_id="r2", limit=200, offset=0)
    assert r["ok"] is True
    assert r["data"]["run_id"] == "r2"
    assert len(r["data"]["jobs"]) == 2


def test_crawler_run_once_uses_pool_and_can_select_default_plan(monkeypatch):
    asyncio.run(_test_crawler_run_once_uses_pool_and_can_select_default_plan(monkeypatch))


async def _test_crawler_run_once_uses_pool_and_can_select_default_plan(monkeypatch):
    """Make sure run_once uses _get_pool (not a missing ensure_pool import) and can call runtime.run_plan_once."""

    from services.crawler import usecases as uc_mod
    from services.crawler.usecases import CrawlerAdminUsecase

    req = types.SimpleNamespace(app=types.SimpleNamespace(state=types.SimpleNamespace()))
    uc = CrawlerAdminUsecase(request=req)

    async def fake_get_pool(_request):
        return object()

    async def fake_list_plans(_pool):
        return [{"id": "p1", "enabled": True, "name": "默认计划"}]

    async def fake_get_plan(_pool, *, plan_id: str):
        return {"id": plan_id, "enabled": True, "name": "默认计划"}

    async def fake_run_plan_once(_app_state, *, plan_id: str):
        assert plan_id == "p1"
        return {"run_id": "r123", "planned": 0}

    monkeypatch.setattr(uc_mod, "_get_pool", fake_get_pool)
    _patch_public_runtime_boundary(monkeypatch, read_overrides=lambda: {})

    import crawler.plans.store as plans_store

    monkeypatch.setattr(plans_store, "list_plans", fake_list_plans)
    monkeypatch.setattr(plans_store, "get_plan", fake_get_plan)

    import crawler.runtime as crawler_runtime

    monkeypatch.setattr(crawler_runtime, "run_plan_once", fake_run_plan_once)

    r = await uc.run_once()
    assert r["ok"] is True
    assert r["data"]["run_id"] == "r123"
