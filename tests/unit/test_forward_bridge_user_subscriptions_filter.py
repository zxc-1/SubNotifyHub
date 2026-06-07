from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from forward_bridge import routes
from forward_bridge.routes_subscription import handle_forward_user_subscribe_list


@pytest.mark.asyncio
async def test_forward_user_subscribe_list_filters_items_by_username(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(routes, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(
        routes,
        "get_subscriptions_snapshot",
        lambda: {
            101: {
                "name": "Alice Show",
                "uuid": "sub-alice-1",
                "selected_seasons": [],
                "raw": {"username": "alice"},
            },
            202: {
                "name": "Bob Show",
                "uuid": "sub-bob-1",
                "selected_seasons": [],
                "raw": {"params": {"username": "bob"}},
            },
            303: {
                "name": "Alice Movie",
                "uuid": "sub-alice-2",
                "selected_seasons": [1],
                "raw": {"subscription_info": {"user_name": "Alice"}},
            },
        },
    )

    result = await handle_forward_user_subscribe_list("alice", refresh=False)

    items = result["data"]["items"]
    assert [item["tmdb_id"] for item in items] == [101, 303]
