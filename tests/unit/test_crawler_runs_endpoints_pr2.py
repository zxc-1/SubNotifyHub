from __future__ import annotations

import asyncio
import types
from types import SimpleNamespace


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
