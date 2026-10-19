from __future__ import annotations

import asyncio
import json

from forward_bridge import routes


def run_async(coro):
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _patch_common(monkeypatch, *, tmdb_id: int = 123) -> None:
    async def _refresh_sub_cache(*args, **kwargs) -> None:
        return None

    monkeypatch.setattr(routes, "_parse_tmdb_from_mediaid", lambda mediaid: tmdb_id)
    monkeypatch.setattr(routes, "refresh_sub_cache", _refresh_sub_cache)
    monkeypatch.setattr(routes, "get_sub_entry", lambda tmdb_id: None)


def test_forward_subscribe_status_rejects_negative_season(monkeypatch) -> None:
    _patch_common(monkeypatch)
    monkeypatch.setattr(routes, "_pending_unsub_active", lambda tmdb_id, season: False)
    monkeypatch.setattr(routes, "_pending_active", lambda tmdb_id, season: False)

    result = run_async(routes.handle_forward_subscribe_status("tmdb:123", season=-1))

    assert result.status_code == 422
    body = json.loads(result.body.decode("utf-8"))
    assert body["ok"] is False
    assert body["code"] == "INVALID_SEASON"
    assert body["data"]["detail"] == "invalid season in subscribe_status: -1 (must be non-negative)"


def test_forward_subscribe_status_reports_pending_subscribe(monkeypatch) -> None:
    _patch_common(monkeypatch)
    monkeypatch.setattr(routes, "_pending_unsub_active", lambda tmdb_id, season: False)
    monkeypatch.setattr(routes, "_pending_active", lambda tmdb_id, season: True)

    result = run_async(routes.handle_forward_subscribe_status("tmdb:123", season=2))

    assert result["ok"] is True
    assert result["data"]["subscribed"] is True
    assert result["data"]["status"] == "pending_subscribe"
    assert result["data"]["mediaid"] == "tmdb:123"


def test_forward_subscribe_status_reports_pending_unsubscribe(monkeypatch) -> None:
    _patch_common(monkeypatch)
    monkeypatch.setattr(routes, "_pending_unsub_active", lambda tmdb_id, season: True)
    monkeypatch.setattr(routes, "_pending_active", lambda tmdb_id, season: False)

    result = run_async(routes.handle_forward_subscribe_status("tmdb:123", season=2))

    assert result["ok"] is True
    assert result["data"]["subscribed"] is False
    assert result["data"]["status"] == "pending_unsubscribe"
    assert result["data"]["mediaid"] == "tmdb:123"


def test_forward_subscribe_status_reports_subscribed(monkeypatch) -> None:
    entry = {
        "uuid": "sub-123",
        "name": "Demo Show",
        "cron": "0 */6 * * *",
        "selected_seasons": [2],
    }
    _patch_common(monkeypatch)
    monkeypatch.setattr(routes, "_pending_unsub_active", lambda tmdb_id, season: False)
    monkeypatch.setattr(routes, "_pending_active", lambda tmdb_id, season: False)
    monkeypatch.setattr(routes, "is_season_subscribed_from_cache", lambda tmdb_id, season: True)
    monkeypatch.setattr(routes, "get_sub_entry", lambda tmdb_id: entry)

    result = run_async(routes.handle_forward_subscribe_status("tmdb:123", season=2))

    assert result["ok"] is True
    assert result["data"]["subscribed"] is True
    assert result["data"]["status"] == "subscribed"
    assert result["data"]["uuid"] == "sub-123"
    assert result["data"]["seasons"] == [2]


def test_forward_subscribe_status_falls_back_to_cached_result_when_refresh_sub_cache_raises(monkeypatch) -> None:
    entry = {
        "uuid": "sub-123",
        "name": "Demo Show",
        "cron": "0 */6 * * *",
        "selected_seasons": [2],
    }

    async def _refresh_sub_cache(*args, **kwargs) -> None:
        raise RuntimeError("refresh blew up")

    monkeypatch.setattr(routes, "_parse_tmdb_from_mediaid", lambda mediaid: 123)
    monkeypatch.setattr(routes, "_pending_unsub_active", lambda tmdb_id, season: False)
    monkeypatch.setattr(routes, "_pending_active", lambda tmdb_id, season: False)
    monkeypatch.setattr(routes, "refresh_sub_cache", _refresh_sub_cache)
    monkeypatch.setattr(routes, "is_season_subscribed_from_cache", lambda tmdb_id, season: True)
    monkeypatch.setattr(routes, "get_sub_entry", lambda tmdb_id: entry)

    result = run_async(routes.handle_forward_subscribe_status("tmdb:123", season=2))

    assert result["ok"] is True
    assert result["data"]["status"] == "subscribed"
    assert result["data"]["uuid"] == "sub-123"
    assert result["data"]["seasons"] == [2]


def test_forward_subscribe_status_reports_not_subscribed(monkeypatch) -> None:
    _patch_common(monkeypatch)
    monkeypatch.setattr(routes, "_pending_unsub_active", lambda tmdb_id, season: False)
    monkeypatch.setattr(routes, "_pending_active", lambda tmdb_id, season: False)
    monkeypatch.setattr(routes, "is_season_subscribed_from_cache", lambda tmdb_id, season: False)

    result = run_async(routes.handle_forward_subscribe_status("tmdb:123", season=2))

    assert result["ok"] is True
    assert result["data"]["subscribed"] is False
    assert result["data"]["status"] == "not_subscribed"
    assert result["data"]["mediaid"] == "tmdb:123"
