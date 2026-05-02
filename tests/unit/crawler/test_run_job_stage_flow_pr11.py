from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from crawler.models.types import Candidate, CrawlJob, Item
from crawler.pipeline import run_job as run_job_module


def test_detail_job_stage_modules_exist() -> None:
    from crawler.pipeline import job_finalize_flow, job_persist_flow, job_prepare_flow

    assert callable(getattr(job_prepare_flow, "prepare_detail_job", None))
    assert callable(getattr(job_persist_flow, "enqueue_job", None))
    assert callable(getattr(job_persist_flow, "ensure_discovered_table", None))
    assert callable(getattr(job_persist_flow, "extract_fetch_meta", None))
    assert callable(getattr(job_persist_flow, "clean_meta_for_detail", None))
    assert callable(getattr(job_persist_flow, "build_discovered_key", None))
    assert callable(getattr(job_persist_flow, "upsert_discovered", None))
    assert callable(getattr(job_persist_flow, "persist_detail_item", None))
    assert callable(getattr(job_finalize_flow, "finalize_detail_job_success", None))
    assert callable(getattr(job_finalize_flow, "finalize_detail_job_failure", None))
    assert callable(getattr(job_finalize_flow, "build_detail_job_result", None))


def test_discover_job_runtime_modules_exist() -> None:
    from crawler.pipeline import candidate_stage, detail_stage, discover_stage, job_cursor_state, job_stage_runtime, result_summary

    assert callable(getattr(job_cursor_state, "DiscoverCursorState", None))
    assert callable(getattr(job_cursor_state, "build_discover_cursor_snapshot", None))
    assert callable(getattr(job_stage_runtime, "create_discover_runtime", None))
    assert callable(getattr(job_stage_runtime, "mark_discover_stage", None))
    assert callable(getattr(job_stage_runtime, "refresh_discover_cursor", None))
    assert callable(getattr(job_stage_runtime, "augment_discover_result", None))
    assert callable(getattr(job_stage_runtime, "attach_discover_failure", None))
    assert callable(getattr(discover_stage, "prepare_discover_job", None))
    assert callable(getattr(candidate_stage, "persist_discovered_candidates", None))
    assert callable(getattr(detail_stage, "schedule_detail_jobs", None))
    assert callable(getattr(result_summary, "build_discover_result", None))


def test_run_job_module_no_longer_owns_discover_runtime_types() -> None:
    assert not hasattr(run_job_module, "DiscoverJobStageTrace")
    assert not hasattr(run_job_module, "DiscoverJobRuntime")


def test_run_job_module_no_longer_owns_detail_stage_shared_helpers() -> None:
    helper_names = [
        "enqueue_job",
        "ensure_discovered_table",
        "_extract_fetch_meta",
        "_clean_meta_for_detail",
        "_discovered_key",
        "upsert_discovered",
    ]
    for helper_name in helper_names:
        assert not hasattr(run_job_module, helper_name), helper_name


@pytest.mark.asyncio
async def test_run_discover_job_refreshes_prepare_cursor_via_stage_runtime_helper(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from crawler.pipeline import job_stage_runtime

    pool = object()
    job = CrawlJob(id="discover-prepare-2", queue="http", source="demo", kind="discover", params={"section": "精品"})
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
    stage_names: list[str] = []
    refresh_calls: list[tuple[run_job_module.DiscoverJobContext | None, run_job_module.DiscoverJobState | None]] = []

    class StrictRuntime:
        __slots__ = ("owner",)

        def __init__(self) -> None:
            self.owner = "job-stage-runtime"

    async def _prepare_discover_job(_pool: object, _job: CrawlJob, _ctx: dict[str, Any]):
        assert _pool is pool
        assert _job is job
        assert _ctx is ctx
        return discover_ctx

    async def _run_plugin_discover(context: run_job_module.DiscoverJobContext):
        assert context is discover_ctx
        return []

    async def _persist_discovered_candidates(
        context: run_job_module.DiscoverJobContext,
        state: run_job_module.DiscoverJobState,
    ) -> None:
        assert context is discover_ctx
        assert state.candidates == []

    async def _schedule_detail_jobs(
        context: run_job_module.DiscoverJobContext,
        state: run_job_module.DiscoverJobState,
    ) -> None:
        assert context is discover_ctx
        assert state.candidates == []

    async def _build_discover_result(
        context: run_job_module.DiscoverJobContext,
        state: run_job_module.DiscoverJobState,
    ) -> dict[str, Any]:
        assert context is discover_ctx
        assert state.candidates == []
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
            "saved": 0,
            "detail_enqueued": 0,
            "offline_enqueued": 0,
            "errors": 0,
        }

    def _create_discover_runtime() -> StrictRuntime:
        return StrictRuntime()

    def _mark_discover_stage(
        runtime: StrictRuntime,
        _job: CrawlJob,
        *,
        stage: str,
        context: run_job_module.DiscoverJobContext | None = None,
        state: run_job_module.DiscoverJobState | None = None,
    ) -> None:
        assert runtime.owner == "job-stage-runtime"
        stage_names.append(stage)
        assert context is None or context is discover_ctx
        assert state is None or state.candidates == []

    def _refresh_discover_cursor(
        runtime: StrictRuntime,
        _job: CrawlJob,
        *,
        context: run_job_module.DiscoverJobContext | None = None,
        state: run_job_module.DiscoverJobState | None = None,
    ) -> None:
        assert runtime.owner == "job-stage-runtime"
        refresh_calls.append((context, state))

    def _augment_discover_result(result: dict[str, Any], runtime: StrictRuntime) -> dict[str, Any]:
        assert runtime.owner == "job-stage-runtime"
        output = dict(result)
        output["stage_trace"] = {
            "stage_names": list(stage_names),
            "failed_stage": None,
            "rollback_reason": None,
        }
        output["cursor_snapshot"] = {
            "source": "demo",
            "stage": "result",
            "discover_mode": "stop_tid",
            "scope": "section:精品",
        }
        return output

    monkeypatch.setattr(run_job_module, "prepare_discover_job", _prepare_discover_job)
    monkeypatch.setattr(run_job_module, "run_plugin_discover", _run_plugin_discover)
    monkeypatch.setattr(run_job_module, "persist_discovered_candidates", _persist_discovered_candidates)
    monkeypatch.setattr(run_job_module, "schedule_detail_jobs", _schedule_detail_jobs)
    monkeypatch.setattr(run_job_module, "build_discover_result", _build_discover_result)
    monkeypatch.setattr(job_stage_runtime, "DiscoverJobRuntime", StrictRuntime)
    monkeypatch.setattr(job_stage_runtime, "create_discover_runtime", _create_discover_runtime, raising=False)
    monkeypatch.setattr(job_stage_runtime, "mark_discover_stage", _mark_discover_stage)
    monkeypatch.setattr(job_stage_runtime, "refresh_discover_cursor", _refresh_discover_cursor, raising=False)
    monkeypatch.setattr(job_stage_runtime, "augment_discover_result", _augment_discover_result)

    result = await run_job_module.run_discover_job(pool, job, ctx)

    assert stage_names == ["prepare", "discover", "persist", "schedule", "result"]
    assert refresh_calls == [(discover_ctx, None)]
    assert result["ok"] is True
    assert result["run_id"] == "discover-prepare-2"
    assert result["discover_count"] == 0
    assert result["pending_detail_jobs"] == []
    assert result["cursor"]["stage"] == "result"
    assert result["stage_trace"]["stage_names"] == ["prepare", "discover", "persist", "schedule", "result"]
    assert result["cursor_snapshot"]["stage"] == "result"


@pytest.mark.asyncio
async def test_run_discover_job_routes_failure_metadata_via_stage_runtime_helper(  # noqa: C901
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from crawler.pipeline import job_stage_runtime

    pool = object()
    job = CrawlJob(id="discover-fail-1", queue="http", source="demo", kind="discover", params={"section": "精品"})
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
    stage_names: list[str] = []
    refresh_calls: list[tuple[run_job_module.DiscoverJobContext | None, run_job_module.DiscoverJobState | None]] = []
    failure_calls: list[dict[str, Any]] = []

    class StrictRuntime:
        __slots__ = ("owner", "cursor_snapshot")

        def __init__(self) -> None:
            self.owner = "job-stage-runtime"
            self.cursor_snapshot = {}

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

    def _create_discover_runtime() -> StrictRuntime:
        return StrictRuntime()

    def _mark_discover_stage(
        runtime: StrictRuntime,
        _job: CrawlJob,
        *,
        stage: str,
        context: run_job_module.DiscoverJobContext | None = None,
        state: run_job_module.DiscoverJobState | None = None,
    ) -> None:
        assert runtime.owner == "job-stage-runtime"
        stage_names.append(stage)
        assert context is None or context is discover_ctx
        if state is None:
            return
        candidate_ids = [cand.external_id for cand in state.candidates]
        if stage == "discover":
            assert candidate_ids == []
            return
        assert candidate_ids == ["101"]

    def _refresh_discover_cursor(
        runtime: StrictRuntime,
        _job: CrawlJob,
        *,
        context: run_job_module.DiscoverJobContext | None = None,
        state: run_job_module.DiscoverJobState | None = None,
    ) -> None:
        assert runtime.owner == "job-stage-runtime"
        refresh_calls.append((context, state))

    def _attach_discover_failure(exc: Exception, runtime: StrictRuntime, *args: Any, **kwargs: Any) -> None:
        assert runtime.owner == "job-stage-runtime"
        job_arg = kwargs.get("job")
        context_arg = kwargs.get("context")
        state_arg = kwargs.get("state")
        if job_arg is None and args:
            job_arg = args[0]
        if context_arg is None and len(args) > 1:
            context_arg = args[1]
        if state_arg is None and len(args) > 2:
            state_arg = args[2]
        failure_calls.append(
            {
                "job": job_arg,
                "context": context_arg,
                "state_candidates": [cand.external_id for cand in state_arg.candidates] if state_arg else [],
            }
        )
        exc.error_code = "persist_failed"
        exc.rollback_reason = "persist_failed"
        exc.stage_trace = {
            "stage_names": list(stage_names),
            "failed_stage": "persist",
            "rollback_reason": "persist_failed",
        }
        exc.cursor_snapshot = {
            "source": "demo",
            "stage": "persist",
            "discover_mode": "stop_tid",
            "scope": "section:精品",
            "last_tid": 101,
        }

    monkeypatch.setattr(run_job_module, "prepare_discover_job", _prepare_discover_job)
    monkeypatch.setattr(run_job_module, "run_plugin_discover", _run_plugin_discover)
    monkeypatch.setattr(run_job_module, "persist_discovered_candidates", _persist_discovered_candidates)
    monkeypatch.setattr(job_stage_runtime, "DiscoverJobRuntime", StrictRuntime)
    monkeypatch.setattr(job_stage_runtime, "create_discover_runtime", _create_discover_runtime, raising=False)
    monkeypatch.setattr(job_stage_runtime, "mark_discover_stage", _mark_discover_stage)
    monkeypatch.setattr(job_stage_runtime, "refresh_discover_cursor", _refresh_discover_cursor, raising=False)
    monkeypatch.setattr(job_stage_runtime, "attach_discover_failure", _attach_discover_failure)

    with pytest.raises(RuntimeError, match="persist boom") as exc_info:
        await run_job_module.run_discover_job(pool, job, ctx)

    exc = exc_info.value
    assert refresh_calls == [(discover_ctx, None)]
    assert failure_calls == [
        {
            "job": job,
            "context": discover_ctx,
            "state_candidates": ["101"],
        }
    ]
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


def test_discover_cursor_snapshot_fallback_does_not_depend_on_run_job_private_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    from crawler.pipeline import job_cursor_state

    job = CrawlJob(
        id="discover-prepare-1",
        queue="http",
        source="sehuatang",
        kind="discover",
        params={"section": "精品", "discover_mode": "stop_tid"},
    )

    monkeypatch.delattr(run_job_module, "_normalize_discover_params", raising=False)
    monkeypatch.delattr(run_job_module, "_stop_tid_scope", raising=False)

    snapshot = job_cursor_state.build_discover_cursor_snapshot(job, stage="prepare")

    assert snapshot == {
        "source": "sehuatang",
        "stage": "prepare",
        "discover_mode": "stop_tid",
        "scope": "section:精品",
    }


@pytest.mark.asyncio
async def test_prepare_detail_job_uses_job_persist_shared_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    from crawler.pipeline import job_persist_flow, job_prepare_flow

    pool = object()
    job = CrawlJob(
        id="detail-prepare-helpers-1",
        queue="browser",
        source="demo",
        kind="detail",
        params={
            "candidate": {
                "external_id": "100",
                "detail_url": "https://detail/100",
                "meta": {"title": "标题", "fetch_meta": {"session_id": "abc"}},
            }
        },
        plan_id="plan-1",
        run_id="run-1",
        plan_name_snapshot="计划快照",
    )
    ctx: dict[str, Any] = {}
    helper_calls: list[tuple[str, Any]] = []

    monkeypatch.delattr(run_job_module, "enqueue_job", raising=False)
    monkeypatch.delattr(run_job_module, "ensure_discovered_table", raising=False)
    monkeypatch.delattr(run_job_module, "_extract_fetch_meta", raising=False)
    monkeypatch.delattr(run_job_module, "_discovered_key", raising=False)
    monkeypatch.setattr(job_prepare_flow, "get_plugins", lambda _ctx: {"demo": SimpleNamespace()})

    async def _ensure_discovered_table(_pool: object) -> None:
        helper_calls.append(("ensure_table", _pool))

    def _extract_fetch_meta(payload: Any) -> dict[str, Any]:
        helper_calls.append(("extract_fetch_meta", payload))
        return {"session_id": "abc"}

    def _build_discovered_key(**kwargs: Any) -> str:
        helper_calls.append(("build_key", kwargs))
        return "detail-key-100"

    async def _enqueue_job(**kwargs: Any) -> None:
        helper_calls.append(("enqueue_job", kwargs))

    monkeypatch.setattr(job_persist_flow, "ensure_discovered_table", _ensure_discovered_table)
    monkeypatch.setattr(job_persist_flow, "extract_fetch_meta", _extract_fetch_meta)
    monkeypatch.setattr(job_persist_flow, "build_discovered_key", _build_discovered_key)
    monkeypatch.setattr(job_persist_flow, "enqueue_job", _enqueue_job)

    prepared = await job_prepare_flow.prepare_detail_job(pool, job, ctx)

    assert isinstance(prepared, job_prepare_flow.DetailJobContext)
    assert prepared.discovered_key == "detail-key-100"
    assert prepared.fetch_meta_candidate == {"session_id": "abc"}

    await prepared.plugin_ctx["enqueue_job"](queue="browser", source="demo", kind="detail", params={"candidate": {"external_id": "101"}})

    assert helper_calls == [
        ("ensure_table", pool),
        ("extract_fetch_meta", {"title": "标题", "fetch_meta": {"session_id": "abc"}}),
        (
            "build_key",
            {
                "detail_url": "https://detail/100",
                "source": "demo",
                "external_id": "100",
                "title": "标题",
                "publish_date": None,
            },
        ),
        (
            "enqueue_job",
            {
                "pool": pool,
                "queue": "browser",
                "source": "demo",
                "kind": "detail",
                "params": {"candidate": {"external_id": "101"}},
                "plan_id": "plan-1",
                "run_id": "run-1",
                "plan_name_snapshot": "计划快照",
            },
        ),
    ]


@pytest.mark.asyncio
async def test_finalize_detail_job_uses_job_persist_shared_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    from crawler.pipeline import job_finalize_flow, job_persist_flow, job_prepare_flow

    prepared = job_prepare_flow.DetailJobContext(
        pool=object(),
        job=CrawlJob(id="detail-finalize-helpers-1", queue="browser", source="demo", kind="detail", params={}),
        ctx={},
        plugin=SimpleNamespace(),
        params={},
        candidate=Candidate(external_id="100", detail_url="https://detail/100", meta={"section": "分类"}),
        plugin_ctx={},
        discovered_key="detail-key-100",
        candidate_meta={"section": "分类", "fetch_meta": {"session_id": "candidate-session"}},
        fetch_meta_candidate={"session_id": "candidate-session"},
        title="标题",
        publish_date=None,
        website="demo",
    )
    item = Item(source="demo", external_id="100", title="标题", raw={"fetch_meta": {"session_id": "materialized-session"}})
    helper_calls: list[tuple[str, Any]] = []

    monkeypatch.delattr(run_job_module, "_extract_fetch_meta", raising=False)
    monkeypatch.delattr(run_job_module, "_clean_meta_for_detail", raising=False)
    monkeypatch.delattr(run_job_module, "upsert_discovered", raising=False)

    def _extract_fetch_meta(payload: Any) -> dict[str, Any]:
        helper_calls.append(("extract_fetch_meta", payload))
        return {"session_id": "materialized-session"}

    def _clean_meta_for_detail(meta: Any) -> dict[str, Any]:
        helper_calls.append(("clean_meta_for_detail", meta))
        return {"section": "分类"}

    async def _upsert_discovered(*args: Any, **kwargs: Any) -> None:
        helper_calls.append(("upsert_discovered", kwargs))

    monkeypatch.setattr(job_persist_flow, "extract_fetch_meta", _extract_fetch_meta)
    monkeypatch.setattr(job_persist_flow, "clean_meta_for_detail", _clean_meta_for_detail)
    monkeypatch.setattr(job_persist_flow, "upsert_discovered", _upsert_discovered)

    await job_finalize_flow.finalize_detail_job_success(prepared, item, "321")
    await job_finalize_flow.finalize_detail_job_failure(prepared, RuntimeError("boom"))

    assert helper_calls == [
        ("extract_fetch_meta", {"fetch_meta": {"session_id": "materialized-session"}}),
        ("clean_meta_for_detail", {"section": "分类", "fetch_meta": {"session_id": "candidate-session"}}),
        (
            "upsert_discovered",
            {
                "key": "detail-key-100",
                "detail_url": "https://detail/100",
                "external_id": "100",
                "title": "标题",
                "publish_date": None,
                "source": "demo",
                "section": "分类",
                "category": None,
                "preview_images": None,
                "raw": {
                    "source": "demo",
                    "candidate_meta": {"section": "分类"},
                    "fetch_meta": {"session_id": "materialized-session"},
                },
                "status": "materialized",
                "article_id": 321,
            },
        ),
        (
            "upsert_discovered",
            {
                "key": "detail-key-100",
                "detail_url": "https://detail/100",
                "external_id": "100",
                "title": "标题",
                "publish_date": None,
                "source": "demo",
                "section": "分类",
                "category": None,
                "preview_images": None,
                "raw": {
                    "source": "demo",
                    "fetch_meta": {"session_id": "candidate-session"},
                },
                "status": "failed",
                "last_error": "boom",
            },
        ),
    ]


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
