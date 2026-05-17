from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from crawler.models.types import CrawlJob
from crawler.pipeline import run_job as run_job_module


def test_run_job_source_no_longer_keeps_discover_and_candidate_stage_helpers() -> None:
    source = Path("crawler/pipeline/run_job.py").read_text(encoding="utf-8")

    assert "async def prepare_discover_job" not in source
    assert "async def persist_discovered_candidates" not in source


def test_run_job_source_no_longer_keeps_detail_schedule_or_result_builder() -> None:
    source = Path("crawler/pipeline/run_job.py").read_text(encoding="utf-8")

    assert "async def schedule_detail_jobs" not in source
    assert "async def build_discover_result" not in source


def test_discover_job_helper_functions_exist() -> None:
    from crawler.pipeline import candidate_stage, detail_stage, discover_stage, result_summary

    assert callable(getattr(discover_stage, "prepare_discover_job", None))
    assert callable(getattr(discover_stage, "run_plugin_discover", None))
    assert callable(getattr(candidate_stage, "persist_discovered_candidates", None))
    assert callable(getattr(candidate_stage, "mark_discovered_candidate_failed", None))
    assert callable(getattr(detail_stage, "schedule_detail_jobs", None))
    assert callable(getattr(result_summary, "build_discover_result", None))
    helper_names = [
        "prepare_discover_job",
        "run_plugin_discover",
        "persist_discovered_candidates",
        "schedule_detail_jobs",
        "build_discover_result",
    ]
    for helper_name in helper_names:
        assert callable(getattr(run_job_module, helper_name, None)), helper_name


def test_run_job_split_helper_aliases_are_static_patch_seams(monkeypatch: pytest.MonkeyPatch) -> None:
    from crawler.pipeline import candidate_stage, discover_stage

    async def _stage_prepare_discover_job(*args: object, **kwargs: object) -> object:
        return {"stage": "prepare"}

    async def _stage_persist_discovered_candidates(*args: object, **kwargs: object) -> None:
        return None

    original_prepare = run_job_module.prepare_discover_job
    original_persist = run_job_module.persist_discovered_candidates

    monkeypatch.setattr(discover_stage, "prepare_discover_job", _stage_prepare_discover_job)
    monkeypatch.setattr(candidate_stage, "persist_discovered_candidates", _stage_persist_discovered_candidates)

    assert run_job_module.prepare_discover_job is original_prepare
    assert run_job_module.persist_discovered_candidates is original_persist


@pytest.mark.asyncio
async def test_run_job_detail_and_result_helpers_follow_stage_module_wrappers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from crawler.pipeline import detail_stage, result_summary

    calls: list[str] = []

    async def _stage_schedule_detail_jobs(
        context: run_job_module.DiscoverJobContext,
        state: run_job_module.DiscoverJobState,
    ) -> None:
        calls.append("schedule")
        assert context.job.source == "demo"
        state.detail_enqueued += 1

    async def _stage_build_discover_result(
        context: run_job_module.DiscoverJobContext,
        state: run_job_module.DiscoverJobState,
        **_kwargs: Any,
    ) -> dict[str, Any]:
        calls.append("result")
        assert context.job.source == "demo"
        return {
            "ok": True,
            "run_id": context.job.id,
            "discover_count": len(state.candidates),
            "pending_detail_jobs": list(state.pending_detail_jobs),
            "cursor": {"source": context.job.source, "stage": "result"},
        }

    monkeypatch.setattr(detail_stage, "schedule_detail_jobs", _stage_schedule_detail_jobs)
    monkeypatch.setattr(result_summary, "build_discover_result", _stage_build_discover_result)

    context = run_job_module.DiscoverJobContext(
        pool=object(),
        job=CrawlJob(id="job-wrapper-1", queue="http", source="demo", kind="discover", params={"section": "精品"}),
        ctx={},
        plugin=object(),
        params={"section": "精品"},
        discover_mode="stop_tid",
        scope="section:精品",
        plugin_ctx={},
    )
    state = run_job_module.DiscoverJobState()

    await run_job_module.schedule_detail_jobs(context, state)
    result = await run_job_module.build_discover_result(context, state)

    assert calls == ["schedule", "result"]
    assert state.detail_enqueued == 1
    assert result == {
        "ok": True,
        "run_id": "job-wrapper-1",
        "discover_count": 0,
        "pending_detail_jobs": [],
        "cursor": {"source": "demo", "stage": "result"},
    }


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
        state.pending_detail_jobs = [{"external_id": "cand-2", "queue": "http"}]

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
            "ok": True,
            "run_id": context.job.run_id or context.job.id,
            "discover_count": len(state.candidates),
            "pending_detail_jobs": list(state.pending_detail_jobs),
            "cursor": {
                "source": context.job.source,
                "stage": "result",
            },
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
        "ok": True,
        "run_id": "job-1",
        "discover_count": 2,
        "pending_detail_jobs": [{"external_id": "cand-2", "queue": "http"}],
        "cursor": {
            "source": "demo",
            "stage": "result",
        },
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


@pytest.mark.asyncio
async def test_schedule_detail_jobs_marks_missing_magnet_failure_via_public_candidate_stage_seam(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from crawler.pipeline import candidate_stage, detail_stage

    enqueue_calls: list[dict[str, Any]] = []
    failure_calls: list[tuple[run_job_module.DiscoverJobContext, dict[str, Any], str]] = []

    async def _enqueue_job(**kwargs: Any) -> None:
        enqueue_calls.append(dict(kwargs))
        if len(enqueue_calls) == 1:
            raise RuntimeError("primary queue boom")

    async def _mark_discovered_candidate_failed(
        context: run_job_module.DiscoverJobContext,
        record: dict[str, Any],
        *,
        last_error: str,
    ) -> None:
        failure_calls.append((context, record, last_error))

    context = run_job_module.DiscoverJobContext(
        pool=object(),
        job=CrawlJob(id="job-2", queue="http", source="demo", kind="discover", params={"section": "精品"}),
        ctx={},
        plugin=object(),
        params={"section": "精品"},
        discover_mode="stop_tid",
        scope="section:精品",
        plugin_ctx={"enqueue_job": _enqueue_job},
    )
    record = {
        "dkey": "demo-101",
        "detail_url": "https://detail/101",
        "external_id": "101",
        "title": "候选 101",
        "publish_date": None,
        "source": "demo",
        "section": "精品",
        "category": None,
        "preview_images": None,
        "fetch_meta": {"from": "discover"},
        "meta_clean": {"fetch_url": "https://fetch/101"},
    }
    state = run_job_module.DiscoverJobState(
        pending_detail_jobs=[
            {
                "reason": "missing_magnet",
                "queue": "http",
                "fallback_queue": "browser",
                "params": {"candidate": {"external_id": "101"}},
                "external_id": "101",
                "record": record,
            }
        ]
    )

    monkeypatch.setattr(candidate_stage, "mark_discovered_candidate_failed", _mark_discovered_candidate_failed)

    await detail_stage.schedule_detail_jobs(context, state)

    assert [call["queue"] for call in enqueue_calls] == ["http", "browser"]
    assert state.detail_enqueued == 1
    assert state.errors == 1
    assert failure_calls == [(context, record, "primary queue boom")]


@pytest.mark.asyncio
async def test_schedule_detail_jobs_records_observability_warning_when_failure_mark_and_fallback_both_fail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from crawler.pipeline import candidate_stage, detail_stage

    enqueue_calls: list[dict[str, Any]] = []

    async def _enqueue_job(**kwargs: Any) -> None:
        enqueue_calls.append(dict(kwargs))
        if kwargs["queue"] == "http":
            raise RuntimeError("primary queue boom")
        raise RuntimeError("fallback queue boom")

    async def _mark_discovered_candidate_failed(
        context: run_job_module.DiscoverJobContext,
        record: dict[str, Any],
        *,
        last_error: str,
    ) -> None:
        del context, record, last_error
        raise RuntimeError("mark failed boom")

    context = run_job_module.DiscoverJobContext(
        pool=object(),
        job=CrawlJob(id="job-3", queue="http", source="demo", kind="discover", params={"section": "精品"}),
        ctx={},
        plugin=object(),
        params={"section": "精品"},
        discover_mode="stop_tid",
        scope="section:精品",
        plugin_ctx={"enqueue_job": _enqueue_job},
    )
    record = {
        "dkey": "demo-101",
        "detail_url": "https://detail/101",
        "external_id": "101",
        "title": "候选 101",
        "publish_date": None,
        "source": "demo",
        "section": "精品",
        "category": None,
        "preview_images": None,
        "fetch_meta": {"from": "discover"},
        "meta_clean": {"fetch_url": "https://fetch/101"},
    }
    state = run_job_module.DiscoverJobState(
        pending_detail_jobs=[
            {
                "reason": "missing_magnet",
                "queue": "http",
                "fallback_queue": "browser",
                "params": {"candidate": {"external_id": "101"}},
                "external_id": "101",
                "record": record,
            }
        ]
    )

    monkeypatch.setattr(candidate_stage, "mark_discovered_candidate_failed", _mark_discovered_candidate_failed)

    await detail_stage.schedule_detail_jobs(context, state)

    assert [call["queue"] for call in enqueue_calls] == ["http", "browser"]
    assert state.detail_enqueued == 0
    assert state.errors == 1
    assert state.observability_warnings == [
        {
            "site": "crawler/run_job:mark_discovered_failed",
            "reason": "mark_discovered_failed_failed",
            "error": "mark failed boom",
            "external_id": "101",
            "status": "failed",
        },
        {
            "site": "crawler/run_job:enqueue_detail_fallback",
            "reason": "enqueue_detail_fallback_failed",
            "error": "fallback queue boom",
            "external_id": "101",
            "status": "detail_retry",
        },
    ]
