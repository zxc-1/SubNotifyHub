import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from time import monotonic

from services.media_workflows.stores.events import EventStore


async def stream_events(
    events: EventStore,
    *,
    after_event_id: int | None,
    filters: dict,
    authorized: Callable[[], Awaitable[bool]],
    heartbeat_seconds: float = 15,
    poll_seconds: float = 0.5,
) -> AsyncIterator[str]:
    cursor = after_event_id
    last_heartbeat = monotonic()
    if not await authorized():
        return
    while True:
        if monotonic() - last_heartbeat >= heartbeat_seconds:
            if not await authorized():
                return
            yield ": keepalive\n\n"
            last_heartbeat = monotonic()
        batch = await events.list(after_event_id=cursor, **filters)
        for event in batch:
            cursor = event["event_id"]
            frame = {k: v for k, v in event.items() if not k.endswith("_ms")}
            data = json.dumps(frame, ensure_ascii=False, separators=(",", ":"))
            yield f"id: {cursor}\nevent: {event['event_type']}\ndata: {data}\n\n"
        if not batch:
            await asyncio.sleep(poll_seconds)
