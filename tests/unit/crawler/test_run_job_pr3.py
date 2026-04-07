from __future__ import annotations

from typing import Any

import pytest

from crawler.models.types import CrawlJob
from crawler.pipeline import run_job as run_job_module


def test_discover_job_helper_functions_exist() -> None:
    helper_names = [
        "prepare_discover_job",
        "run_plugin_discover",
        "persist_discovered_candidates",
        "schedule_detail_jobs",
        "build_discover_result",
    ]
    for helper_name in helper_names:
        assert callable(getattr(run_job_module, helper_name, None)), helper_name


@pytest.mark.asyncio
async def test_run_discover_job_uses_split_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    pool = object()
    job = CrawlJob(id="job-1", queue="http", source="demo", kind="discover", params={"section": "精品"})
    ctx: dict[str, Any] = {"cover_download_enabled": False}
    discover_ctx = run_job_module.DiscoverJobContext(
        pool=pool,
        job=job,
        ctx=ctx,
        plugin=object(),
        params={"section": "精品"},
        discover_mode="stop_tid",
        scope="section:精品",
    )
    calls: list[str] = []

    async def _prepare_discover_job(_pool: object, _job: CrawlJob, _ctx: dict[str, Any]):
        calls.append("prepare")
        assert _pool is pool
        assert _job is job
        assert _ctx is ctx
        return discover_ctx

    async def _run_plugin_discover(context: run_job_module.DiscoverJobContext):
        calls.append("discover")
        assert context is discover_ctx
        return ["cand-1", "cand-2"]

    async def _persist_discovered_candidates(
        context: run_job_module.DiscoverJobContext,
        state: run_job_module.DiscoverJobState,
    ) -> None:
        calls.append("persist")
        assert context is discover_ctx
        assert state.candidates == ["cand-1", "cand-2"]
        state.saved = 2
        state.detail_enqueued = 1

    async def _schedule_detail_jobs(
        context: run_job_module.DiscoverJobContext,
        state: run_job_module.DiscoverJobState,
    ) -> None:
        calls.append("schedule")
        assert context is discover_ctx
        assert state.saved == 2
        assert state.detail_enqueued == 1

    async def _build_discover_result(
        context: run_job_module.DiscoverJobContext,
        state: run_job_module.DiscoverJobState,
    ) -> dict[str, Any]:
        calls.append("result")
        assert context is discover_ctx
        assert state.candidates == ["cand-1", "cand-2"]
        return {
            "source": context.job.source,
            "candidates": len(state.candidates),
            "saved": state.saved,
            "detail_enqueued": state.detail_enqueued,
            "offline_enqueued": state.offline_enqueued,
            "errors": state.errors,
        }

    monkeypatch.setattr(run_job_module, "prepare_discover_job", _prepare_discover_job)
    monkeypatch.setattr(run_job_module, "run_plugin_discover", _run_plugin_discover)
    monkeypatch.setattr(run_job_module, "persist_discovered_candidates", _persist_discovered_candidates)
    monkeypatch.setattr(run_job_module, "schedule_detail_jobs", _schedule_detail_jobs)
    monkeypatch.setattr(run_job_module, "build_discover_result", _build_discover_result)

    result = await run_job_module.run_discover_job(pool, job, ctx)

    assert calls == ["prepare", "discover", "persist", "schedule", "result"]
    assert result == {
        "source": "demo",
        "candidates": 2,
        "saved": 2,
        "detail_enqueued": 1,
        "offline_enqueued": 0,
        "errors": 0,
        "stage_trace": {
            "stage_names": ["prepare", "discover", "persist", "schedule", "result"],
            "failed_stage": None,
            "rollback_reason": None,
        },
        "cursor_snapshot": {
            "source": "demo",
            "stage": "result",
            "discover_mode": "stop_tid",
            "scope": "section:精品",
        },
    }
