from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from crawler.models.types import Candidate, CrawlJob, Item
from crawler.pipeline import run_job as run_job_module


def test_detail_job_stage_modules_exist() -> None:
    from crawler.pipeline import job_finalize_flow, job_persist_flow, job_prepare_flow

    assert callable(getattr(job_prepare_flow, "prepare_detail_job", None))
    assert callable(getattr(job_persist_flow, "persist_detail_item", None))
    assert callable(getattr(job_finalize_flow, "finalize_detail_job_success", None))
    assert callable(getattr(job_finalize_flow, "finalize_detail_job_failure", None))
    assert callable(getattr(job_finalize_flow, "build_detail_job_result", None))


@pytest.mark.asyncio
async def test_run_detail_job_uses_stage_flows(monkeypatch: pytest.MonkeyPatch) -> None:
    from crawler.pipeline import job_finalize_flow, job_persist_flow, job_prepare_flow

    pool = object()
    job = CrawlJob(id="detail-1", queue="browser", source="demo", kind="detail", params={"candidate": {"external_id": "100"}})
    ctx: dict[str, Any] = {"cover_download_enabled": False}
    calls: list[str] = []

    async def _fetch_detail(plugin_ctx: dict[str, Any], candidate: Candidate) -> Item:
        calls.append("execute")
        assert plugin_ctx["job"] is job
        assert candidate.external_id == "100"
        return Item(source="demo", external_id="100", title="标题", raw={})

    prepared = job_prepare_flow.DetailJobContext(
        pool=pool,
        job=job,
        ctx=ctx,
        plugin=SimpleNamespace(fetch_detail=_fetch_detail),
        params={"candidate": {"external_id": "100"}},
        candidate=Candidate(external_id="100", detail_url="https://detail/100", meta={"title": "标题"}),
        plugin_ctx={"job": job, "params": {"candidate": {"external_id": "100"}}},
        discovered_key="detail-key",
        candidate_meta={"title": "标题"},
        fetch_meta_candidate={},
        title="标题",
        publish_date=None,
        website="demo",
    )

    async def _prepare_detail_job(_pool: object, _job: CrawlJob, _ctx: dict[str, Any]):
        calls.append("prepare")
        assert _pool is pool
        assert _job is job
        assert _ctx is ctx
        return prepared

    async def _persist_detail_item(context: job_prepare_flow.DetailJobContext, item: Item) -> str:
        calls.append("persist")
        assert context is prepared
        assert item.title == "标题"
        return "321"

    async def _finalize_detail_job_success(context: job_prepare_flow.DetailJobContext, item: Item, tid_str: str) -> None:
        calls.append("finalize-success")
        assert context is prepared
        assert item.external_id == "100"
        assert tid_str == "321"

    async def _build_detail_job_result(context: job_prepare_flow.DetailJobContext) -> dict[str, Any]:
        calls.append("result")
        assert context is prepared
        return {"source": context.job.source, "kind": "detail", "saved": 1, "offline_enqueued": 0}

    monkeypatch.setattr(job_prepare_flow, "prepare_detail_job", _prepare_detail_job)
    monkeypatch.setattr(job_persist_flow, "persist_detail_item", _persist_detail_item)
    monkeypatch.setattr(job_finalize_flow, "finalize_detail_job_success", _finalize_detail_job_success)
    monkeypatch.setattr(job_finalize_flow, "build_detail_job_result", _build_detail_job_result)

    result = await run_job_module.run_detail_job(pool, job, ctx)

    assert calls == ["prepare", "execute", "persist", "finalize-success", "result"]
    assert result == {"source": "demo", "kind": "detail", "saved": 1, "offline_enqueued": 0}


@pytest.mark.asyncio
async def test_run_detail_job_calls_failure_finalizer(monkeypatch: pytest.MonkeyPatch) -> None:
    from crawler.pipeline import job_finalize_flow, job_prepare_flow

    pool = object()
    job = CrawlJob(id="detail-2", queue="browser", source="demo", kind="detail", params={"candidate": {"external_id": "boom"}})
    ctx: dict[str, Any] = {}
    calls: list[str] = []

    async def _fetch_detail(_plugin_ctx: dict[str, Any], _candidate: Candidate) -> Item:
        calls.append("execute")
        raise RuntimeError("boom")

    prepared = job_prepare_flow.DetailJobContext(
        pool=pool,
        job=job,
        ctx=ctx,
        plugin=SimpleNamespace(fetch_detail=_fetch_detail),
        params={"candidate": {"external_id": "boom"}},
        candidate=Candidate(external_id="boom", detail_url="https://detail/boom", meta={}),
        plugin_ctx={"job": job},
        discovered_key="detail-key-boom",
        candidate_meta={},
        fetch_meta_candidate={},
        title="boom",
        publish_date=None,
        website="demo",
    )

    async def _prepare_detail_job(_pool: object, _job: CrawlJob, _ctx: dict[str, Any]):
        calls.append("prepare")
        return prepared

    async def _finalize_detail_job_failure(context: job_prepare_flow.DetailJobContext, exc: Exception) -> None:
        calls.append("finalize-failure")
        assert context is prepared
        assert str(exc) == "boom"

    monkeypatch.setattr(job_prepare_flow, "prepare_detail_job", _prepare_detail_job)
    monkeypatch.setattr(job_finalize_flow, "finalize_detail_job_failure", _finalize_detail_job_failure)

    with pytest.raises(RuntimeError, match="boom"):
        await run_job_module.run_detail_job(pool, job, ctx)

    assert calls == ["prepare", "execute", "finalize-failure"]
