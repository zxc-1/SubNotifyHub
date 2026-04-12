from __future__ import annotations

from typing import Any

import pytest

from crawler.models.types import Candidate, CrawlJob
from crawler.pipeline import run_job as run_job_module


@pytest.mark.asyncio
async def test_pipeline_contract_keeps_pending_detail_jobs_and_cursor_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pool = object()
    job = CrawlJob(id="job-1", run_id="run-1", queue="http", source="demo", kind="discover", params={"section": "精品"})
    ctx: dict[str, Any] = {}
    discover_ctx = run_job_module.DiscoverJobContext(
        pool=pool,
        job=job,
        ctx=ctx,
        plugin=object(),
        params={"section": "精品"},
        discover_mode="stop_tid",
        scope="section:精品",
    )

    async def _prepare_discover_job(_pool: object, _job: CrawlJob, _ctx: dict[str, Any]):
        assert _pool is pool
        assert _job is job
        assert _ctx is ctx
        return discover_ctx

    async def _run_plugin_discover(context: run_job_module.DiscoverJobContext):
        assert context is discover_ctx
        return [Candidate(external_id="101", detail_url="https://detail/101")]

    async def _persist_discovered_candidates(
        context: run_job_module.DiscoverJobContext,
        state: run_job_module.DiscoverJobState,
    ) -> None:
        assert context is discover_ctx
        state.pending_detail_jobs.append({"external_id": "101", "queue": "http"})

    async def _schedule_detail_jobs(
        context: run_job_module.DiscoverJobContext,
        state: run_job_module.DiscoverJobState,
    ) -> None:
        assert context is discover_ctx
        assert state.pending_detail_jobs == [{"external_id": "101", "queue": "http"}]

    async def _update_source_cursor_max_int(*_args: Any, **_kwargs: Any) -> None:
        return None

    async def _merge_source_cursor(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        return {}

    monkeypatch.setattr(run_job_module, "prepare_discover_job", _prepare_discover_job)
    monkeypatch.setattr(run_job_module, "run_plugin_discover", _run_plugin_discover)
    monkeypatch.setattr(run_job_module, "persist_discovered_candidates", _persist_discovered_candidates)
    monkeypatch.setattr(run_job_module, "schedule_detail_jobs", _schedule_detail_jobs)
    monkeypatch.setattr(run_job_module, "update_source_cursor_max_int", _update_source_cursor_max_int)
    monkeypatch.setattr(run_job_module, "merge_source_cursor", _merge_source_cursor)

    result = await run_job_module.run_discover_job(pool, job, ctx)

    assert {"ok", "run_id", "discover_count", "pending_detail_jobs", "cursor"} <= set(result)
    assert result["ok"] is True
    assert result["run_id"] == "run-1"
    assert result["discover_count"] == 1
    assert result["pending_detail_jobs"] == [{"external_id": "101", "queue": "http"}]
    assert result["cursor"]["source"] == "demo"
    assert result["cursor"]["stage"] == "result"
