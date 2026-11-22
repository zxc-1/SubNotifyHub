from __future__ import annotations

import pytest

from forward_bridge import subscription_state_repo


@pytest.mark.asyncio
async def test_get_entry_degrades_when_short_refresh_raises(monkeypatch) -> None:
    events: list[str] = []
    subscription_state_repo.SUB_CACHE.clear()

    async def _refresh_sub_cache(*, force: bool = False) -> None:
        events.append(f"refresh:{force}")
        raise RuntimeError("cache refresh unavailable")

    def _create_task_logged(coro, *, name: str, log):  # type: ignore[no-untyped-def]
        events.append(f"background:{name}")
        coro.close()
        return object()

    monkeypatch.setattr(subscription_state_repo, "refresh_sub_cache", _refresh_sub_cache)
    monkeypatch.setattr(subscription_state_repo, "create_task_logged", _create_task_logged)

    entry = await subscription_state_repo.SubscriptionStateRepo().get_entry(1396)

    assert entry is None
    assert events == ["refresh:False", "background:refresh_sub_cache"]


@pytest.mark.asyncio
async def test_get_entry_returns_copy_of_cached_entry() -> None:
    subscription_state_repo.SUB_CACHE.clear()
    subscription_state_repo.SUB_CACHE[1396] = {"media_type": "tv", "uuid": "sub-tv", "name": "original", "raw": {"title": "raw-original"}}
    try:
        entry = await subscription_state_repo.SubscriptionStateRepo().get_entry(1396)
        assert entry is not None
        entry["name"] = "mutated"
        entry["raw"]["title"] = "raw-mutated"

        assert subscription_state_repo.SUB_CACHE[1396]["name"] == "original"
        assert subscription_state_repo.SUB_CACHE[1396]["raw"]["title"] == "raw-original"
    finally:
        subscription_state_repo.SUB_CACHE.clear()


@pytest.mark.asyncio
async def test_refresh_entry_returns_copy_of_cached_entry(monkeypatch) -> None:
    async def _strict_refresh() -> dict:
        subscription_state_repo.SUB_CACHE[1396] = {"media_type": "tv", "uuid": "sub-tv", "name": "original", "raw": {"title": "raw-original"}}
        return dict(subscription_state_repo.SUB_CACHE)

    subscription_state_repo.SUB_CACHE.clear()
    monkeypatch.setattr(subscription_state_repo, "refresh_sub_cache_strict", _strict_refresh)
    try:
        entry = await subscription_state_repo.SubscriptionStateRepo().refresh_entry(1396)
        assert entry is not None
        entry["name"] = "mutated"
        entry["raw"]["title"] = "raw-mutated"

        assert subscription_state_repo.SUB_CACHE[1396]["name"] == "original"
        assert subscription_state_repo.SUB_CACHE[1396]["raw"]["title"] == "raw-original"
    finally:
        subscription_state_repo.SUB_CACHE.clear()


@pytest.mark.asyncio
async def test_get_entry_returns_none_for_unparseable_tmdb_id(monkeypatch) -> None:
    events: list[str] = []

    async def _refresh_sub_cache(*, force: bool = False) -> None:
        events.append(f"refresh:{force}")

    def _create_task_logged(coro, *, name: str, log):  # type: ignore[no-untyped-def]
        events.append(f"background:{name}")
        coro.close()
        return object()

    subscription_state_repo.SUB_CACHE.clear()
    monkeypatch.setattr(subscription_state_repo, "refresh_sub_cache", _refresh_sub_cache)
    monkeypatch.setattr(subscription_state_repo, "create_task_logged", _create_task_logged)

    entry = await subscription_state_repo.SubscriptionStateRepo().get_entry("bad-tmdb")  # type: ignore[arg-type]

    assert entry is None
    assert events == []


@pytest.mark.asyncio
async def test_refresh_entry_returns_none_for_unparseable_tmdb_id(monkeypatch) -> None:
    events: list[str] = []

    async def _refresh_sub_cache(*, force: bool = False) -> None:
        events.append(f"refresh:{force}")

    subscription_state_repo.SUB_CACHE.clear()
    monkeypatch.setattr(subscription_state_repo, "refresh_sub_cache", _refresh_sub_cache)

    entry = await subscription_state_repo.SubscriptionStateRepo().refresh_entry("bad-tmdb")  # type: ignore[arg-type]

    assert entry is None
    assert events == []


@pytest.mark.asyncio
async def test_strict_refresh_rejects_unknown_identity(monkeypatch) -> None:
    from forward_bridge import sub_cache
    from forward_bridge.subscription_identity import SubscriptionStateUnavailable

    async def refresh() -> dict:
        sub_cache.SUB_CACHE.clear()
        sub_cache.SUB_CACHE.update(
            sub_cache._build_subscription_cache(
                [
                    {"uuid": "unknown", "params": {"tmdb_id": 42}},
                ]
            )
        )
        return dict(sub_cache.SUB_CACHE)

    monkeypatch.setattr(subscription_state_repo, "refresh_sub_cache_strict", refresh, raising=False)
    try:
        with pytest.raises(SubscriptionStateUnavailable, match="identity_unavailable"):
            await subscription_state_repo.SubscriptionStateRepo().refresh_entry(42, "tv")
    finally:
        sub_cache.SUB_CACHE.clear()
