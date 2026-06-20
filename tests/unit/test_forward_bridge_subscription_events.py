from __future__ import annotations

import pytest

from forward_bridge import subscription_events
from forward_bridge.models import ForwardSubscribePayload


@pytest.mark.asyncio
async def test_subscription_events_success_notify_runtime_error_is_best_effort(monkeypatch) -> None:
    events: list[str] = []

    async def _notify_raises(event: str, _payload: dict[str, object]) -> None:
        events.append(f"notify:{event}")
        raise RuntimeError("notify backend unavailable")

    monkeypatch.setattr(subscription_events, "notify_mediahelp", _notify_raises)

    await subscription_events.SubscriptionEvents().emit_success(
        "created",
        ForwardSubscribePayload(tmdbid="1396", name="Breaking Bad", type="tv"),
        tmdb_id=1396,
        media_type="tv",
    )

    assert events == ["notify:mediahelp_sub_created"]
