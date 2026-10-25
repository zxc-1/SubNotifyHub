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
            {"uuid": "special", "params": {"tmdb_id": 101, "selected_seasons": [0]}},
            {"uuid": "regular", "params": {"tmdb_id": 101, "selected_seasons": [2]}},
        ]
    )
    monkeypatch.setattr(sub_cache, "SUB_CACHE", cache)
    monkeypatch.setattr(sub_cache, "get_enable_season_filter", lambda: True)

    assert cache[101]["selected_seasons"] == [0, 2]
    assert sub_cache.is_season_subscribed_from_cache(101, 0) is True
    assert sub_cache.is_season_subscribed_from_cache(101, 1) is False
    assert sub_cache.is_season_subscribed_from_cache(101, 2) is True


@pytest.mark.asyncio
async def test_update_seasons_sends_special_instead_of_all_seasons(monkeypatch):
    cache = {101: {"uuid": "special", "selected_seasons": [0, 2], "raw": {"params": {"media_type": "tv"}}}}
    request = AsyncMock(return_value=(200, {"code": 0}, None, "ok"))
    monkeypatch.setattr(sub_ops, "SUB_CACHE", cache)
    monkeypatch.setattr(sub_ops, "refresh_sub_cache", AsyncMock())
    monkeypatch.setattr(sub_ops, "mh_request_json", request)
    monkeypatch.setattr(sub_ops, "_url_subscription_base", lambda: "http://mediahelp.test/api/v1/subscription")
    monkeypatch.setattr(sub_ops, "notify_mediahelp", AsyncMock())

    assert (await sub_ops.mh_update_subscription_seasons(101, [0]))[0] is True
    assert request.call_args.kwargs["json"]["params"]["selected_seasons"] == [0]
    assert cache[101]["selected_seasons"] == [0]


@pytest.mark.asyncio
@pytest.mark.parametrize("season, remaining", [(0, [2]), (2, [0])])
async def test_unsubscribe_preserves_other_seasons(monkeypatch, season, remaining):
    update = AsyncMock(return_value=(True, "updated"))
    delete = AsyncMock(return_value=(True, "deleted"))
    monkeypatch.setattr(subscriptions_tasks, "SUB_CACHE", {101: {"selected_seasons": [0, 2]}})
    monkeypatch.setattr(subscriptions_tasks, "refresh_sub_cache", AsyncMock())
    monkeypatch.setattr(subscriptions_tasks, "mh_update_subscription_seasons", update)
    monkeypatch.setattr(subscriptions_tasks, "mh_delete_subscription", delete)

    assert await subscriptions_tasks.unsubscribe_with_season(101, season) == {"ok": True, "message": "updated_seasons"}
    update.assert_awaited_once_with(101, remaining)
    delete.assert_not_awaited()
