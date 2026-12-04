from unittest.mock import AsyncMock

import pytest

from forward_bridge import sub_cache, sub_ops, subscriptions_tasks
from forward_bridge.seasons import parse_selected_seasons


@pytest.mark.parametrize("selected", [[0], ["0"], ["S00"], "S00", [0, 2, 0]])
def test_special_season_is_not_all_seasons(selected):
    expected = [0, 2] if selected == [0, 2, 0] else [0]
    assert parse_selected_seasons(selected) == (False, expected)


@pytest.mark.parametrize("selected", [None, [], "", "all", ["*"]])
def test_empty_selection_still_means_all_seasons(selected):
    assert parse_selected_seasons(selected) == (True, [])


def test_cache_refresh_keeps_special_season_separate(monkeypatch):
    cache = sub_cache._build_subscription_cache(
        [
            {"uuid": "special", "params": {"tmdb_id": 101, "media_type": "tv", "selected_seasons": [0]}},
            {"uuid": "regular", "params": {"tmdb_id": 101, "media_type": "tv", "selected_seasons": [2]}},
        ]
    )
    monkeypatch.setattr(sub_cache, "SUB_CACHE", cache)
    monkeypatch.setattr(sub_cache, "get_enable_season_filter", lambda: True)

    assert cache[("tv", 101)]["selected_seasons"] == [0, 2]
    assert sub_cache.is_season_subscribed_from_cache(101, 0) is True
    assert sub_cache.is_season_subscribed_from_cache(101, 1) is False
    assert sub_cache.is_season_subscribed_from_cache(101, 2) is True


@pytest.fixture
def remote_special(monkeypatch, tmp_path):
    from forward_bridge import subscription_coordination, subscription_receipts

    remote = [{"uuid": "special", "params": {"tmdb_id": 101, "media_type": "tv", "selected_seasons": [0, 2]}}]
    monkeypatch.setattr(subscription_coordination, "coordination_root", lambda: tmp_path)
    monkeypatch.setattr(subscription_receipts, "coordination_root", lambda: tmp_path)
    monkeypatch.setattr(sub_cache, "have_token", lambda: True)

    async def listing(*, strict=False):
        assert strict
        return remote

    request = AsyncMock(return_value=(200, {"code": 0}, None, "ok"))
    monkeypatch.setattr(sub_cache, "mh_list_subscriptions", listing)
    monkeypatch.setattr(sub_ops, "mh_request_json", request)
    monkeypatch.setattr(sub_ops, "notify_mediahelp", AsyncMock())
    sub_cache.SUB_CACHE.clear()
    yield request
    sub_cache.SUB_CACHE.clear()


@pytest.mark.asyncio
async def test_update_seasons_sends_special_instead_of_all_seasons(remote_special):
    assert (await sub_ops.mh_update_subscription_seasons(101, [0], media_type="tv"))[0] is True
    assert remote_special.call_args.args[0] == "PUT"
    assert remote_special.call_args.kwargs["json"]["params"]["selected_seasons"] == [0]
    assert sub_cache.get_sub_entry(101, "tv")["selected_seasons"] == [0]


@pytest.mark.asyncio
@pytest.mark.parametrize("season, remaining", [(0, [2]), (2, [0])])
async def test_unsubscribe_preserves_other_seasons(remote_special, season, remaining):
    assert await subscriptions_tasks.unsubscribe_with_season(101, season, media_type="tv") == {"ok": True, "message": "updated_seasons"}
    remote_special.assert_awaited_once()
    assert remote_special.call_args.args[0] == "PUT"
    assert remote_special.call_args.kwargs["json"]["params"]["selected_seasons"] == remaining
