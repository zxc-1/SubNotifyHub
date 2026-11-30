from __future__ import annotations

import pytest

from forward_bridge import sub_cache, sub_ops, subscription_coordination, subscription_receipts, subscriptions_tasks


@pytest.fixture
def remote_state(monkeypatch, tmp_path):
    requests, remote = [], []
    monkeypatch.setattr(subscription_coordination, "coordination_root", lambda: tmp_path)
    monkeypatch.setattr(subscription_receipts, "coordination_root", lambda: tmp_path)
    monkeypatch.setattr(sub_cache, "have_token", lambda: True)

    async def listing(*, strict=False):
        assert strict
        return remote

    async def request(method, url, **kwargs):
        requests.append((method, kwargs.get("json")))
        return 200, {"code": 0}, "", "updated"

    async def notify(*args, **kwargs):
        pass

    monkeypatch.setattr(sub_cache, "mh_list_subscriptions", listing)
    monkeypatch.setattr(sub_ops, "mh_request_json", request)
    monkeypatch.setattr(sub_ops, "notify_mediahelp", notify)
    sub_cache.SUB_CACHE.clear()
    yield remote, requests
    sub_cache.SUB_CACHE.clear()


@pytest.mark.asyncio
async def test_unsubscribe_with_season_parses_string_selected_seasons(remote_state) -> None:
    remote, requests = remote_state
    remote.append({"uuid": "tv-101", "params": {"tmdb_id": 101, "media_type": "tv", "selected_seasons": ["S01", "S02"]}})
    result = await subscriptions_tasks.unsubscribe_with_season(101, 1, media_type="tv")
    assert result == {"ok": True, "message": "updated_seasons"}
    assert len(requests) == 1
    assert requests[0][0] == "PUT"
    assert requests[0][1]["params"]["selected_seasons"] == [2]


@pytest.mark.asyncio
async def test_unsubscribe_with_season_fails_closed_when_cache_entry_missing(remote_state) -> None:
    _remote, requests = remote_state
    result = await subscriptions_tasks.unsubscribe_with_season(101, 2, media_type="tv")
    assert result["ok"] is False
    assert "state_unavailable" in result["detail"]
    assert requests == []
