from __future__ import annotations

import pytest

from forward_bridge import sub_cache


@pytest.mark.asyncio
async def test_refresh_sub_cache_preserves_all_uuids_for_same_tmdb_id(monkeypatch: pytest.MonkeyPatch) -> None:
    sub_cache.SUB_CACHE.clear()
    monkeypatch.setattr(sub_cache, "have_token", lambda: True)

    async def fake_mh_list_subscriptions() -> list[dict]:
        return [
            {"uuid": "uuid-season-1", "params": {"tmdb_id": 777, "name": "Demo", "selected_seasons": [1]}},
            {"uuid": "uuid-season-2", "params": {"tmdb_id": 777, "name": "Demo", "selected_seasons": [2]}},
        ]

    monkeypatch.setattr(sub_cache, "mh_list_subscriptions", fake_mh_list_subscriptions)

    await sub_cache._refresh_sub_cache_impl(force=True)

    entry = sub_cache.SUB_CACHE[777]
    assert entry["uuid"] == "uuid-season-1"
    assert entry["selected_seasons"] == [1, 2]
    assert entry["uuids"] == ["uuid-season-1", "uuid-season-2"]
    assert [item["uuid"] for item in entry["subscriptions"]] == ["uuid-season-1", "uuid-season-2"]
