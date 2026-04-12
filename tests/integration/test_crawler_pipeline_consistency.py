from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import ANY

import pytest

from crawler.models.types import Candidate, CrawlJob
from crawler.pipeline import run_job as run_job_module


def test_run_job_source_moves_discover_candidate_owner_to_stage_modules() -> None:
    source = Path("crawler/pipeline/run_job.py").read_text(encoding="utf-8")

    assert "async def prepare_discover_job" not in source
    assert "async def persist_discovered_candidates" not in source


def test_run_job_source_moves_detail_schedule_and_result_owner_to_stage_modules() -> None:
    source = Path("crawler/pipeline/run_job.py").read_text(encoding="utf-8")

    assert "async def schedule_detail_jobs" not in source
    assert "async def build_discover_result" not in source


@pytest.mark.asyncio
async def test_discover_pipeline_stage_trace_and_cursor_snapshot_are_stable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pool = object()
    job = CrawlJob(id="job-1", queue="http", source="demo", kind="discover", params={"section": "精品"})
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
    cursor_ops: list[tuple[Any, ...]] = []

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
        assert [cand.external_id for cand in state.candidates] == ["101"]
        state.saved = 1

    async def _schedule_detail_jobs(
        context: run_job_module.DiscoverJobContext,
        state: run_job_module.DiscoverJobState,
    ) -> None:
        assert context is discover_ctx
        assert state.saved == 1

    async def _update_source_cursor_max_int(
        _pool: object,
        source: str,
        scope: str,
        key: str,
        value: int,
    ) -> None:
        cursor_ops.append(("update", source, scope, key, value))

    async def _merge_source_cursor(
        _pool: object,
        source: str,
        scope: str,
        patch: dict[str, Any],
    ) -> dict[str, Any]:
        cursor_ops.append(("merge", source, scope, patch))
        return patch

    monkeypatch.setattr(run_job_module, "prepare_discover_job", _prepare_discover_job)
    monkeypatch.setattr(run_job_module, "run_plugin_discover", _run_plugin_discover)
    monkeypatch.setattr(run_job_module, "persist_discovered_candidates", _persist_discovered_candidates)
    monkeypatch.setattr(run_job_module, "schedule_detail_jobs", _schedule_detail_jobs)
    monkeypatch.setattr(run_job_module, "update_source_cursor_max_int", _update_source_cursor_max_int)
    monkeypatch.setattr(run_job_module, "merge_source_cursor", _merge_source_cursor)

    result = await run_job_module.run_discover_job(pool, job, ctx)

    assert result["stage_trace"] == {
        "stage_names": ["prepare", "discover", "persist", "schedule", "result"],
        "failed_stage": None,
        "rollback_reason": None,
    }
    assert result["cursor_snapshot"] == {
        "source": "demo",
        "stage": "result",
        "discover_mode": "stop_tid",
        "scope": "section:精品",
        "last_tid": 101,
    }
    assert cursor_ops == [
        ("update", "demo", "section:精品", "last_tid", 101),
        ("merge", "demo", "section:精品", {"last_scan_at": ANY}),
    ]


@pytest.mark.asyncio
async def test_discover_pipeline_failure_preserves_cursor_snapshot_and_blocks_cursor_advance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pool = object()
    job = CrawlJob(id="job-2", queue="http", source="demo", kind="discover", params={"section": "精品"})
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
    cursor_ops: list[tuple[Any, ...]] = []

    async def _prepare_discover_job(_pool: object, _job: CrawlJob, _ctx: dict[str, Any]):
        return discover_ctx

    async def _run_plugin_discover(context: run_job_module.DiscoverJobContext):
        assert context is discover_ctx
        return [Candidate(external_id="101", detail_url="https://detail/101")]

    async def _persist_discovered_candidates(
        context: run_job_module.DiscoverJobContext,
        state: run_job_module.DiscoverJobState,
    ) -> None:
        assert context is discover_ctx
        assert [cand.external_id for cand in state.candidates] == ["101"]
        raise RuntimeError("persist boom")

    async def _schedule_detail_jobs(
        _context: run_job_module.DiscoverJobContext,
        _state: run_job_module.DiscoverJobState,
    ) -> None:
        raise AssertionError("persist 失败后不应进入 schedule")

    async def _update_source_cursor_max_int(*args: Any, **kwargs: Any) -> None:
        cursor_ops.append(("update", args, kwargs))

    async def _merge_source_cursor(*args: Any, **kwargs: Any) -> dict[str, Any]:
        cursor_ops.append(("merge", args, kwargs))
        return {}

    monkeypatch.setattr(run_job_module, "prepare_discover_job", _prepare_discover_job)
    monkeypatch.setattr(run_job_module, "run_plugin_discover", _run_plugin_discover)
    monkeypatch.setattr(run_job_module, "persist_discovered_candidates", _persist_discovered_candidates)
    monkeypatch.setattr(run_job_module, "schedule_detail_jobs", _schedule_detail_jobs)
    monkeypatch.setattr(run_job_module, "update_source_cursor_max_int", _update_source_cursor_max_int)
    monkeypatch.setattr(run_job_module, "merge_source_cursor", _merge_source_cursor)

    with pytest.raises(RuntimeError, match="persist boom") as exc_info:
        await run_job_module.run_discover_job(pool, job, ctx)

    exc = exc_info.value
    assert getattr(exc, "error_code", None) == "persist_failed"
    assert getattr(exc, "rollback_reason", None) == "persist_failed"
    assert getattr(exc, "stage_trace", None) == {
        "stage_names": ["prepare", "discover", "persist"],
        "failed_stage": "persist",
        "rollback_reason": "persist_failed",
    }
    assert getattr(exc, "cursor_snapshot", None) == {
        "source": "demo",
        "stage": "persist",
        "discover_mode": "stop_tid",
        "scope": "section:精品",
        "last_tid": 101,
    }
    assert cursor_ops == []
