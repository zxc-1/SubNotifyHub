import asyncio

import pytest

from core import logging as logctx
from domain.media_workflows.models import CommandContext


def test_context_scope_and_media_requests_are_logged_with_correct_trace():
    from services.media_workflows.business_log import MediaBusinessLog

    context = CommandContext("admin:a", "admin_api", "request", "trace-media", "native:i", parent_span_id="parent")
    with logctx.set_trace_id("outer"):
        with MediaBusinessLog().bind(context, job_id="job", attempt_no=1, span_id="attempt"):
            assert (logctx.get_trace_id(), logctx.get_span_id(), logctx.get_parent_span_id()) == ("trace-media", "attempt", "parent")
        assert logctx.get_trace_id() == "outer"
    assert logctx.is_user_path("/api/media/jobs")
    assert not logctx.is_user_path("/api/media-unrelated")


@pytest.mark.asyncio
async def test_committed_logging_keeps_failed_emit_from_replaying_and_hides_secrets(tmp_path, caplog):
    from services.media_workflows.business_log import MediaBusinessLog
    from services.media_workflows.db import Db
    from services.media_workflows.migrations import apply_migrations
    from services.media_workflows.stores.events import EventStore

    path = tmp_path / "logs.db"
    await apply_migrations(path)
    db = await Db.open(path)
    log = MediaBusinessLog()

    def projection(event):
        log.emit_committed(event)
        raise OSError("log writer unavailable")

    events = EventStore(db, on_committed=projection)
    ctx = CommandContext("admin:a", "admin_api", "request", "trace-id", "native:i")

    async def record(tx):
        return await events.append_in(
            tx,
            "log.recorded",
            context=ctx,
            owner_key="library:default",
            level="WARNING",
            code="EXTERNAL_TIMEOUT",
            payload={"message": "token=private-dont-log", "counts": {"files": 4}, "body": {"cookie": "private-dont-log"}},
        )

    try:
        with pytest.raises(ValueError):
            async with db.transaction() as tx:
                await record(tx)
                raise ValueError()
        assert not await events.list(owner_key="library:default")
        for _ in range(2):
            async with db.transaction() as tx:
                await record(tx)
        assert len(await events.list(owner_key="library:default")) == 2
        records = [r for r in caplog.records if getattr(r, "kv", {}).get("code") == "EXTERNAL_TIMEOUT"]
        assert len(records) == 2
        assert "private-dont-log" not in str([r.kv for r in records])
    finally:
        await db.close()


@pytest.mark.asyncio
async def test_concurrent_jobs_with_the_same_warning_keep_their_traces_after_reopen(tmp_path, monkeypatch, caplog):
    from domain.media_workflows.models import JobCommand
    from services.media_workflows.business_log import MediaBusinessLog
    from services.media_workflows.db import Db
    from services.media_workflows.jobs.registry import JobOutcome, JobRegistry
    from services.media_workflows.jobs.runner import JobRunner
    from services.media_workflows.migrations import apply_migrations
    from services.media_workflows.stores.events import EventStore
    from services.media_workflows.stores.jobs import JobStore

    monkeypatch.setenv("BIZ_DETAIL", "false")
    path = tmp_path / "concurrent.db"
    await apply_migrations(path)
    jobs = await JobStore.open(path)
    expected = set()
    try:
        for key in ("first", "second"):
            context = CommandContext("admin:a", "admin_api", key, f"trace-{key}", "native:i")
            command = JobCommand(
                kind="library.scan", subject_ref=key, dedupe_key=key, payload={}, config_revision=1, owner_key="library:default", context=context
            )
            receipt = await jobs.create(command)
            expected.add((receipt.job_id, context.trace_id))
    finally:
        await jobs.close()

    barrier = asyncio.Barrier(2)

    async def needs_review(execution):
        await barrier.wait()
        assert logctx.get_trace_id() == execution.context.trace_id
        return JobOutcome("waiting_review", code="SHARED_WARNING")

    db = await Db.open(path)
    try:
        log = MediaBusinessLog()
        events = EventStore(db, on_committed=log.emit_committed)
        jobs = JobStore(db, events=events)
        registry = JobRegistry()
        registry.register("library.scan", needs_review)
        runner = JobRunner(jobs, registry, worker_id="test", lease_ms=6000, heartbeat_ms=1000, max_execution=2, bind=log.bind)
        async with asyncio.timeout(5):
            assert all(await asyncio.gather(runner.run_once(), runner.run_once()))
        warnings = await events.list(code="SHARED_WARNING", level="WARNING")
        records = [r.kv for r in caplog.records if r.levelname == "WARNING" and getattr(r, "kv", {}).get("code") == "SHARED_WARNING"]
        assert len(warnings) == len(records) == 2
        assert {(item["job_id"], item["trace_id"]) for item in warnings} == expected
        assert {(item["event_id"], item["job_id"], item["trace_id"]) for item in records} == {
            (item["event_id"], item["job_id"], item["trace_id"]) for item in warnings
        }
    finally:
        await db.close()
