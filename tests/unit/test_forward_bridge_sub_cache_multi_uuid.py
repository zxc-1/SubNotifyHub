from __future__ import annotations

import pytest

from forward_bridge import sub_cache


@pytest.mark.asyncio
async def test_refresh_sub_cache_preserves_all_uuids_for_same_tmdb_id(monkeypatch: pytest.MonkeyPatch) -> None:
    sub_cache.SUB_CACHE.clear()
    monkeypatch.setattr(sub_cache, "have_token", lambda: True)

    async def fake_mh_list_subscriptions() -> list[dict]:
        return [
            {"uuid": "uuid-season-1", "params": {"tmdb_id": 777, "media_type": "tv", "name": "Demo", "selected_seasons": [1]}},
            {"uuid": "uuid-season-2", "params": {"tmdb_id": 777, "media_type": "tv", "name": "Demo", "selected_seasons": [2]}},
        ]

    monkeypatch.setattr(sub_cache, "mh_list_subscriptions", fake_mh_list_subscriptions)

    await sub_cache._refresh_sub_cache_impl(force=True)

    entry = sub_cache.SUB_CACHE[("tv", 777)]
    assert entry["uuid"] == "uuid-season-1"
    assert entry["selected_seasons"] == [1, 2]
    assert entry["uuids"] == ["uuid-season-1", "uuid-season-2"]
    assert [item["uuid"] for item in entry["subscriptions"]] == ["uuid-season-1", "uuid-season-2"]


def test_cache_isolates_movie_and_tv_with_same_id() -> None:
    cache = sub_cache._build_subscription_cache(
        [
            {"uuid": "movie-42", "params": {"tmdb_id": 42, "media_type": "movie", "selected_seasons": []}},
            {"uuid": "tv-42", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [1]}},
        ]
    )
    assert set(cache) == {("movie", 42), ("tv", 42)}
    sub_cache.SUB_CACHE.clear()
    sub_cache.SUB_CACHE.update(cache)
    try:
        assert sub_cache.get_sub_entry(42, "movie")["uuid"] == "movie-42"
        assert sub_cache.get_sub_entry(42, "tv")["selected_seasons"] == [1]
        assert sub_cache.get_sub_entry(42) is None
        assert sub_cache.get_sub_entry(42, "movie")["tmdb_id"] == 42
    finally:
        sub_cache.SUB_CACHE.clear()


def test_unknown_entry_does_not_prove_a_typed_subscription() -> None:
    sub_cache.SUB_CACHE.clear()
    sub_cache.SUB_CACHE.update(
        sub_cache._build_subscription_cache(
            [
                {"uuid": "unknown-42", "params": {"tmdb_id": 42, "selected_seasons": [1]}},
            ]
        )
    )
    try:
        assert sub_cache.get_sub_entry(42) is None
        assert sub_cache.get_sub_entry(42, "tv") is None
        assert sub_cache.is_season_subscribed_from_cache(42, 1, "tv") is False
    finally:
        sub_cache.SUB_CACHE.clear()


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_page", ["http", "json", "shape"])
async def test_strict_list_rejects_incomplete_pagination(monkeypatch, bad_page) -> None:
    from forward_bridge import mh_api
    from forward_bridge.subscription_identity import SubscriptionStateUnavailable

    async def request(*args, **kwargs):
        if kwargs["params"]["page"] == 1:
            return 200, {"data": {"items": [{"uuid": str(n)} for n in range(20)], "total": 21}}, "", ""
        if bad_page == "http":
            return 500, {}, "", "server error"
        if bad_page == "json":
            return 200, {}, "invalid json", "oops"
        return 200, {"data": {"items": "invalid"}}, "", ""

    monkeypatch.setattr(mh_api, "mh_request_json", request)
    with pytest.raises(SubscriptionStateUnavailable, match="state_unavailable"):
        await mh_api.mh_list_subscriptions(strict=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["items", "subscriptions", "rows", "list"])
@pytest.mark.parametrize("nested", [False, True])
async def test_strict_list_uses_the_validated_container(monkeypatch, field, nested) -> None:
    from forward_bridge import mh_api

    row = {"uuid": "tv-42", "params": {"tmdb_id": 42, "media_type": "tv", "selected_seasons": [1]}}
    container = {field: [row], "total": 1, "page_size": 20}
    root = {"code": 200, "data": container} if nested else {"code": 200, **container}

    async def request(*args, **kwargs):
        return 200, root, "", ""

    monkeypatch.setattr(mh_api, "mh_request_json", request)
    assert await mh_api.mh_list_subscriptions(strict=True) == [row]


@pytest.mark.asyncio
async def test_strict_list_does_not_replace_explicit_empty_primary_container(monkeypatch) -> None:
    from forward_bridge import mh_api

    async def request(*args, **kwargs):
        return 200, {"data": {"items": [], "subscriptions": [{"uuid": "unselected"}]}}, "", ""

    monkeypatch.setattr(mh_api, "mh_request_json", request)
    assert await mh_api.mh_list_subscriptions(strict=True) == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "metadata",
    [{"total": 2}, {"total": "invalid"}, {"total": -1}, {"total": True}, {"page_size": 0}, {"page_size": -1}, {"page_size": "bad"}],
)
@pytest.mark.parametrize("nested", [False, True])
async def test_strict_list_rejects_unverifiable_pagination_metadata(monkeypatch, metadata, nested) -> None:
    from forward_bridge import mh_api
    from forward_bridge.subscription_identity import SubscriptionStateUnavailable

    container = {"items": [{"uuid": "one-row"}], **metadata}
    root = {"data": container} if nested else container

    async def request(*args, **kwargs):
        return 200, root, "", ""

    monkeypatch.setattr(mh_api, "mh_request_json", request)
    with pytest.raises(SubscriptionStateUnavailable, match="state_unavailable"):
        await mh_api.mh_list_subscriptions(strict=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [{"code": 500}, {"success": False}, {"error": "unavailable"}, {"errors": ["unavailable"]}])
@pytest.mark.parametrize("nested", [False, True])
async def test_strict_list_rejects_explicit_failure_with_empty_items(monkeypatch, failure, nested) -> None:
    from forward_bridge import mh_api
    from forward_bridge.subscription_identity import SubscriptionStateUnavailable

    container = {"items": [], **failure}
    root = {"code": 200, "data": container} if nested else container

    async def request(*args, **kwargs):
        return 200, root, "", ""

    monkeypatch.setattr(mh_api, "mh_request_json", request)
    with pytest.raises(SubscriptionStateUnavailable, match="state_unavailable"):
        await mh_api.mh_list_subscriptions(strict=True)
