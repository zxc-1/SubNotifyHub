from __future__ import annotations

import pytest

from forward_bridge import subscriptions_tasks


@pytest.mark.asyncio
async def test_unsubscribe_with_season_parses_string_selected_seasons(monkeypatch: pytest.MonkeyPatch) -> None:
    update_calls: list[tuple[int, list[int]]] = []

    async def refresh_sub_cache() -> None:
        return None

    async def mh_update_subscription_seasons(tmdb_id: int, new_seasons: list[int]) -> tuple[bool, str]:
        update_calls.append((tmdb_id, list(new_seasons)))
        return True, "updated"

    async def mh_delete_subscription(tmdb_id: int, *, trigger_season: int | None = None) -> tuple[bool, str]:
        pytest.fail(f"unexpected full delete for tmdb_id={tmdb_id}, trigger_season={trigger_season}")

    monkeypatch.setattr(subscriptions_tasks, "refresh_sub_cache", refresh_sub_cache)
    monkeypatch.setattr(subscriptions_tasks, "mh_update_subscription_seasons", mh_update_subscription_seasons)
    monkeypatch.setattr(subscriptions_tasks, "mh_delete_subscription", mh_delete_subscription)
    subscriptions_tasks.SUB_CACHE.clear()
    subscriptions_tasks.SUB_CACHE[101] = {"selected_seasons": ["S01", "S02"]}

    try:
        result = await subscriptions_tasks.unsubscribe_with_season(101, 1)
    finally:
        subscriptions_tasks.SUB_CACHE.clear()

    assert result == {"ok": True, "message": "updated_seasons"}
    assert update_calls == [(101, [2])]


@pytest.mark.asyncio
async def test_unsubscribe_with_season_fails_closed_when_cache_entry_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    delete_calls: list[tuple[int, int | None]] = []

    async def refresh_sub_cache() -> None:
        return None

    async def mh_update_subscription_seasons(tmdb_id: int, new_seasons: list[int]) -> tuple[bool, str]:
        pytest.fail(f"unexpected season update for tmdb_id={tmdb_id}, new_seasons={new_seasons}")

    async def mh_delete_subscription(tmdb_id: int, *, trigger_season: int | None = None) -> tuple[bool, str]:
        delete_calls.append((tmdb_id, trigger_season))
        return True, "deleted"

    monkeypatch.setattr(subscriptions_tasks, "refresh_sub_cache", refresh_sub_cache)
    monkeypatch.setattr(subscriptions_tasks, "mh_update_subscription_seasons", mh_update_subscription_seasons)
    monkeypatch.setattr(subscriptions_tasks, "mh_delete_subscription", mh_delete_subscription)
    subscriptions_tasks.SUB_CACHE.clear()

    result = await subscriptions_tasks.unsubscribe_with_season(101, 2)

    assert result["ok"] is False
    assert "cache" in result["detail"]
    assert delete_calls == []
