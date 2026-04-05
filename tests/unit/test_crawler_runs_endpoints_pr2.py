from __future__ import annotations

import asyncio
import types

import pytest


def test_run_query_handler_deps_are_minimal():
    from services.crawler import usecases as uc_mod
    from services.crawler.usecases import CrawlerAdminUsecase

    req = types.SimpleNamespace(app=types.SimpleNamespace(state=types.SimpleNamespace()))
    uc = CrawlerAdminUsecase(request=req)

    assert uc._run_query_handler_deps() == {
        "request": req,
        "get_pool": uc_mod._get_pool,
        "resp_ok": uc_mod._resp_ok,
    }


def test_crawler_list_runs_does_not_import_missing_ensure_pool(monkeypatch):
    asyncio.run(_test_crawler_list_runs_does_not_import_missing_ensure_pool(monkeypatch))


async def _test_crawler_list_runs_does_not_import_missing_ensure_pool(monkeypatch):
    """Regression: /admin/crawler/runs used to crash because it imported ensure_pool from wrong module."""

    from services.crawler import run_handlers
    from services.crawler import usecases as uc_mod
    from services.crawler.usecases import CrawlerAdminUsecase

    # Dummy request
    req = types.SimpleNamespace(app=types.SimpleNamespace(state=types.SimpleNamespace()))
    uc = CrawlerAdminUsecase(request=req)

    async def fake_get_pool(_request):
        return object()

    async def fake_list_runs(*, request, plan_id=None, limit=50, offset=0, get_pool, resp_ok, **_unused):
        assert limit == 50
        assert offset == 0
        pool = await get_pool(request)
        assert pool is not None
        return resp_ok({"runs": [], "plan_id": plan_id, "limit": limit, "offset": offset})

    monkeypatch.setattr(uc_mod, "_get_pool", fake_get_pool)
    assert not hasattr(run_handlers, "list_runs")

    from services.crawler import run_query_handlers

    monkeypatch.setattr(run_query_handlers, "list_runs", fake_list_runs)

    r = await uc.list_runs(plan_id=None, limit=50, offset=0)
    assert r["ok"] is True
    assert r["data"]["runs"] == []


def test_crawler_get_run_returns_404_when_missing(monkeypatch):
    asyncio.run(_test_crawler_get_run_returns_404_when_missing(monkeypatch))


async def _test_crawler_get_run_returns_404_when_missing(monkeypatch):
    from fastapi import HTTPException

    from services.crawler import run_handlers
    from services.crawler import usecases as uc_mod
    from services.crawler.usecases import CrawlerAdminUsecase

    req = types.SimpleNamespace(app=types.SimpleNamespace(state=types.SimpleNamespace()))
    uc = CrawlerAdminUsecase(request=req)

    async def fake_get_pool(_request):
        return object()

    async def fake_get_run(*, request, run_id, get_pool, resp_ok, **_unused):
        assert run_id == "r1"
        pool = await get_pool(request)
        assert pool is not None
        raise HTTPException(status_code=404, detail={"error": "RUN_NOT_FOUND", "run_id": run_id})

    monkeypatch.setattr(uc_mod, "_get_pool", fake_get_pool)
    assert not hasattr(run_handlers, "get_run")

    from services.crawler import run_query_handlers

    monkeypatch.setattr(run_query_handlers, "get_run", fake_get_run)

    with pytest.raises(HTTPException) as ei:
        await uc.get_run(run_id="r1")
    assert ei.value.status_code == 404


def test_crawler_list_run_jobs_happy_path(monkeypatch):
    asyncio.run(_test_crawler_list_run_jobs_happy_path(monkeypatch))


async def _test_crawler_list_run_jobs_happy_path(monkeypatch):
    from services.crawler import run_handlers
    from services.crawler import usecases as uc_mod
    from services.crawler.usecases import CrawlerAdminUsecase

    req = types.SimpleNamespace(app=types.SimpleNamespace(state=types.SimpleNamespace()))
    uc = CrawlerAdminUsecase(request=req)

    async def fake_get_pool(_request):
        return object()

    async def fake_list_run_jobs(*, request, run_id, limit=200, offset=0, get_pool, resp_ok, **_unused):
        assert run_id == "r2"
        pool = await get_pool(request)
        assert pool is not None
        return resp_ok({"run_id": run_id, "jobs": [{"id": "j1"}, {"id": "j2"}], "limit": limit, "offset": offset})

    monkeypatch.setattr(uc_mod, "_get_pool", fake_get_pool)
    assert not hasattr(run_handlers, "list_run_jobs")

    from services.crawler import run_query_handlers

    monkeypatch.setattr(run_query_handlers, "list_run_jobs", fake_list_run_jobs)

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

    import crawler.plans.store as plans_store

    monkeypatch.setattr(plans_store, "list_plans", fake_list_plans)
    monkeypatch.setattr(plans_store, "get_plan", fake_get_plan)

    import crawler.runtime as crawler_runtime

    monkeypatch.setattr(crawler_runtime, "run_plan_once", fake_run_plan_once)

    r = await uc.run_once()
    assert r["ok"] is True
    assert r["data"]["run_id"] == "r123"
