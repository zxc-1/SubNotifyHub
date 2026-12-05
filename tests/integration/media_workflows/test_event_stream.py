import asyncio

import pytest

pytestmark = pytest.mark.asyncio


async def test_cursor_expiry_is_reported_before_stream(media_client):
    runtime = media_client.runtime
    await runtime.db.execute("UPDATE mw_runtime_control SET events_pruned_through_id=9")
    result = await media_client.get("/api/media/events", headers={"Last-Event-ID": "5"})
    assert result.status_code == 409 and result.json()["error"]["code"] == "EVENT_CURSOR_EXPIRED"


async def test_committed_events_replayed_once_and_session_revocation_ends_stream(media_client):
    from domain.media_workflows.models import CommandContext
    from services.media_workflows.jobs.event_stream import stream_events

    runtime = media_client.runtime
    ctx = CommandContext("admin:test", "admin_api", "req", "trace", runtime.backend_instance_id)
    async with runtime.db.transaction() as tx:
        first = await runtime.events.append_in(tx, "queue.updated", context=ctx, owner_key="library:default", payload={"revision": 2})
        await runtime.events.append_in(tx, "log.recorded", context=ctx, owner_key="library:default", payload={"message": "ready"})
    checks = [True, True, False]

    async def authenticated():
        return checks.pop(0) if checks else False

    stream = stream_events(
        runtime.events,
        after_event_id=first["event_id"],
        filters={"owner_key": "library:default"},
        authorized=authenticated,
        heartbeat_seconds=0.01,
        poll_seconds=0.001,
    )
    frames = [item async for item in stream]
    assert "event: log.recorded" in frames[0] and "event: queue.updated" not in "".join(frames)
    assert frames.count(": keepalive\n\n") == 1
    assert not asyncio.current_task().cancelled()
