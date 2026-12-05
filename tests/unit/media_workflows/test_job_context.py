import json
import sqlite3
from dataclasses import replace

import pytest

from domain.media_workflows.models import CommandContext, JobCommand
from services.media_workflows.db import Db
from services.media_workflows.migrations import apply_migrations

pytestmark = pytest.mark.asyncio


def new_command():
    return JobCommand(
        "library.scan",
        "root:0",
        "test",
        {},
        1,
        "library:default",
        CommandContext("admin:one", "admin_api", "request-create", "trace-create", "native:test"),
    )


async def test_context_child_and_retry_span_survive_reopen(tmp_path):
    from services.media_workflows.stores.events import EventStore
    from services.media_workflows.stores.jobs import JobStore

    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    db = await Db.open(path)
    first_store = JobStore(db, clock=lambda: 100)
    parent = await first_store.create(new_command())
    parent_span = (await first_store.get(parent.job_id))["attempts"][0]["span_id"]
    child_context = CommandContext("tg:one", "tg", "request-child", "trace-child", "native:test", "trace-create", parent_span)
    child = await first_store.create(replace(new_command(), context=child_context, parent_job_id=parent.job_id, dedupe_key="child", priority=70))
    old = await first_store.claim("old", 100, 100)
    assert old is not None and old.job_id == child.job_id
    await first_store.checkpoint(old, "copy", {"state": "confirmed", "processed": 1})
    await first_store.finish(old, "partial_success", {})
    before = await first_store.get(child.job_id)
    await db.close()
    db = await Db.open(path)
    jobs = JobStore(db, clock=lambda: 200)
    operator = CommandContext("admin:two", "admin_api", "request-retry", "trace-retry", "native:test")
    try:
        await jobs.retry(child.job_id, before["revision"], context=operator)
        after = await jobs.get(child.job_id)
        assert after["parent_job_id"] == parent.job_id
        assert after["context"]["actor_key"] == "tg:one"
        assert after["context"]["parent_span_id"] == parent_span
        assert after["attempts"][1]["span_id"] != before["attempts"][0]["span_id"]
        assert after["attempts"][1]["trigger_context"]["actor_key"] == "admin:two"
        assert after["steps"][0]["state"] == "confirmed"
        event = (await EventStore(db).list(job_id=child.job_id))[-1]
        assert event["actor_key"] == "admin:two"
        assert event["trace_id"] == "trace-retry"
        assert event["request_id"] == "request-retry"
        assert event["payload"]["original_trace_id"] == "trace-child"
    finally:
        await db.close()


async def test_failed_event_insert_rolls_back_job_state_and_attempt(tmp_path):
    from services.media_workflows.stores.jobs import JobStore

    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    db = await Db.open(path)
    jobs = JobStore(db, clock=lambda: 100)
    try:
        await db.execute("CREATE TRIGGER reject_job_event BEFORE INSERT ON mw_job_events BEGIN SELECT RAISE(ABORT, 'event failure'); END")
        with pytest.raises(sqlite3.IntegrityError, match="event failure"):
            await jobs.create(new_command())
        assert not await db.fetchall("SELECT * FROM mw_jobs")
        assert not await db.fetchall("SELECT * FROM mw_job_attempts")
        await db.execute("DROP TRIGGER reject_job_event")
        entry = await jobs.create(new_command())
        await db.execute(
            "CREATE TRIGGER reject_job_event BEFORE INSERT ON mw_job_events WHEN NEW.event_type = 'job.updated' BEGIN SELECT RAISE(ABORT, 'event failure'); END"
        )
        with pytest.raises(sqlite3.IntegrityError, match="event failure"):
            await jobs.claim("never-started", 100, 100)
        current = await jobs.get(entry.job_id)
        assert current["state"] == "queued" and current["started_at"] is None
    finally:
        await db.close()


async def test_events_drop_sensitive_fields_and_keep_pruned_cursor_after_empty_table(tmp_path):
    from domain.media_workflows.errors import MediaWorkflowError
    from services.media_workflows.stores.events import EventStore

    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    db = await Db.open(path)
    events = EventStore(db)
    try:
        async with db.transaction() as tx:
            event = await events.append_in(
                tx,
                "log.recorded",
                owner_key="library:default",
                context=new_command().context,
                payload={
                    "message": "share https%253A%252F%252Fexample.org%252Fx%253Fpassword%253Dsecret-url",
                    "remedy": 'SDK failed {"token":"secret-message"}',
                    "counts": {"verified": 3, "password": "secret-nested"},
                    "sdk_response": {"cookie": "secret-cookie"},
                    "progress": {"phase": "copy", "processed": 3, "token": "secret-progress"},
                },
                code="READ_FAILED",
                level="WARNING",
                now_ms=100,
            )
        listed = await events.list(code="READ_FAILED", level="WARNING")
        assert listed == [event]
        assert "secret-" not in json.dumps(listed)
        assert "secret-" not in (await db.fetchone("SELECT payload_json FROM mw_job_events"))[0]
        assert event["payload"]["counts"] == {"verified": 3}
        assert await events.prune(200) == 1
        assert await events.watermark() == event["event_id"]
        assert await events.list() == []
        with pytest.raises(MediaWorkflowError) as err:
            await events.list(after_event_id=0)
        assert err.value.code == "EVENT_CURSOR_EXPIRED"
    finally:
        await db.close()


async def test_events_project_after_commit_and_discard_rolled_back_events(tmp_path):
    from services.media_workflows.stores.events import EventStore

    path = tmp_path / "runtime.db"
    await apply_migrations(path)
    db = await Db.open(path)
    projected = []
    try:
        events = EventStore(db, on_committed=projected.append)
        async with db.transaction() as tx:
            event = await events.append_in(tx, "queue.updated", owner_key="library:default", context=new_command().context, now_ms=100)
            assert not projected
        assert projected == [event]
        with pytest.raises(ValueError, match="rollback"):
            async with db.transaction() as tx:
                await events.append_in(tx, "queue.updated", owner_key="library:default", context=new_command().context, now_ms=101)
                raise ValueError("rollback")
        assert projected == [event]
        assert await events.list() == [event]
    finally:
        await db.close()
