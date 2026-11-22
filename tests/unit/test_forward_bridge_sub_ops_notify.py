from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from forward_bridge import sub_ops


@pytest.mark.asyncio
async def test_update_subscription_returns_success_when_success_notify_fails(monkeypatch) -> None:
    events: list[str] = []
    sub_ops.SUB_CACHE.clear()
    sub_ops.SUB_CACHE[("tv", 1396)] = {
        "uuid": "sub-uuid",
        "name": "Breaking Bad",
        "media_type": "tv",
        "tmdb_id": 1396,
        "selected_seasons": [1],
        "raw": {
            "uuid": "sub-uuid",
            "name": "Breaking Bad",
            "cron": "0 */6 * * *",
            "params": {"media_type": "tv", "selected_seasons": [1]},
        },
    }

    async def _notify_raises(event: str, _payload: dict[str, object]) -> None:
        events.append(f"notify:{event}")
        raise RuntimeError("notify backend unavailable")

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(sub_ops, "_url_subscription_base", lambda: "http://mediahelp.local/api/v1/subscription")
    monkeypatch.setattr(sub_ops, "mh_request_json", AsyncMock(return_value=(200, {"code": 0, "message": "ok"}, None, "ok")))
    monkeypatch.setattr(sub_ops, "notify_mediahelp", _notify_raises)
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_update_subscription_seasons(1396, [2, 3])

    assert (ok, detail) == (True, "ok")
    assert sub_ops.SUB_CACHE[("tv", 1396)]["selected_seasons"] == [2, 3]
    assert sub_ops.SUB_CACHE[("tv", 1396)]["raw"]["params"]["selected_seasons"] == [2, 3]
    assert events == ["notify:mediahelp_sub_updated_seasons", "metric:forwardbridge_sub_update"]


@pytest.mark.asyncio
async def test_update_subscription_returns_success_when_success_notify_os_error(monkeypatch) -> None:
    events: list[str] = []
    sub_ops.SUB_CACHE.clear()
    sub_ops.SUB_CACHE[("tv", 1396)] = {
        "uuid": "sub-uuid",
        "name": "Breaking Bad",
        "media_type": "tv",
        "tmdb_id": 1396,
        "selected_seasons": [1],
        "raw": {
            "uuid": "sub-uuid",
            "name": "Breaking Bad",
            "params": {"selected_seasons": [1]},
        },
    }

    async def _notify_raises(event: str, _payload: dict[str, object]) -> None:
        events.append(f"notify:{event}")
        raise OSError("notify transport closed")

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(sub_ops, "_url_subscription_base", lambda: "http://mediahelp.local/api/v1/subscription")
    monkeypatch.setattr(sub_ops, "mh_request_json", AsyncMock(return_value=(200, {"code": 0, "message": "ok"}, None, "ok")))
    monkeypatch.setattr(sub_ops, "notify_mediahelp", _notify_raises)
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_update_subscription_seasons(1396, [2])

    assert (ok, detail) == (True, "ok")
    assert sub_ops.SUB_CACHE[("tv", 1396)]["selected_seasons"] == [2]
    assert events == ["notify:mediahelp_sub_updated_seasons", "metric:forwardbridge_sub_update"]


@pytest.mark.asyncio
async def test_update_subscription_ignores_non_dict_notify_context(monkeypatch) -> None:
    events: list[str] = []
    sub_ops.SUB_CACHE.clear()
    sub_ops.SUB_CACHE[("tv", 1396)] = {
        "uuid": "sub-uuid",
        "name": "Breaking Bad",
        "media_type": "tv",
        "tmdb_id": 1396,
        "selected_seasons": [1],
        "raw": {
            "uuid": "sub-uuid",
            "name": "Breaking Bad",
            "params": {"selected_seasons": [1]},
        },
    }

    async def _notify(event: str, payload: dict[str, object]) -> None:
        events.append(f"notify:{event}:{payload.get('title')}:{payload.get('selected_seasons')}")

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(sub_ops, "_url_subscription_base", lambda: "http://mediahelp.local/api/v1/subscription")
    monkeypatch.setattr(sub_ops, "mh_request_json", AsyncMock(return_value=(200, {"code": 0, "message": "ok"}, None, "ok")))
    monkeypatch.setattr(sub_ops, "notify_mediahelp", _notify)
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_update_subscription_seasons(1396, [2], ctx_notify=["bad"])  # type: ignore[arg-type]

    assert (ok, detail) == (True, "ok")
    assert events == [
        "notify:mediahelp_sub_updated_seasons:Breaking Bad:[2]",
        "metric:forwardbridge_sub_update",
    ]


@pytest.mark.asyncio
async def test_update_subscription_returns_failure_for_unparseable_tmdb_id(monkeypatch) -> None:
    events: list[str] = []

    async def _refresh_sub_cache() -> None:
        events.append("refresh")

    async def _notify(event: str, payload: dict[str, object]) -> None:
        events.append(f"notify:{event}:{payload.get('tmdb_id')}:{payload.get('detail')}")

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", _refresh_sub_cache)
    monkeypatch.setattr(sub_ops, "notify_mediahelp", _notify)
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_update_subscription_seasons("bad-tmdb", [1])  # type: ignore[arg-type]

    assert ok is False
    assert "invalid tmdb_id" in detail
    assert events == [
        "metric:forwardbridge_sub_update_failed",
        "notify:mediahelp_sub_update_failed:bad-tmdb:invalid tmdb_id: bad-tmdb",
    ]


@pytest.mark.asyncio
async def test_update_subscription_rejects_non_integer_float_tmdb_id(monkeypatch) -> None:
    events: list[str] = []
    request = AsyncMock(return_value=(200, {"code": 0, "message": "ok"}, None, "ok"))
    sub_ops.SUB_CACHE.clear()
    sub_ops.SUB_CACHE[("tv", 1396)] = {
        "uuid": "sub-uuid",
        "name": "Breaking Bad",
        "media_type": "tv",
        "tmdb_id": 1396,
        "selected_seasons": [1],
        "raw": {
            "uuid": "sub-uuid",
            "name": "Breaking Bad",
            "params": {"selected_seasons": [1]},
        },
    }

    async def _refresh_sub_cache() -> None:
        events.append("refresh")

    async def _notify(event: str, payload: dict[str, object]) -> None:
        events.append(f"notify:{event}:{payload.get('tmdb_id')}:{payload.get('detail')}")

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", _refresh_sub_cache)
    monkeypatch.setattr(sub_ops, "mh_request_json", request)
    monkeypatch.setattr(sub_ops, "notify_mediahelp", _notify)
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_update_subscription_seasons(1396.5, [2])  # type: ignore[arg-type]

    assert ok is False
    assert "invalid tmdb_id" in detail
    request.assert_not_called()
    assert sub_ops.SUB_CACHE[("tv", 1396)]["selected_seasons"] == [1]
    assert events == [
        "metric:forwardbridge_sub_update_failed",
        "notify:mediahelp_sub_update_failed:1396.5:invalid tmdb_id: 1396.5",
    ]


@pytest.mark.asyncio
async def test_update_subscription_rejects_non_positive_tmdb_id(monkeypatch) -> None:
    events: list[str] = []
    request = AsyncMock(return_value=(200, {"code": 0, "message": "ok"}, None, "ok"))
    sub_ops.SUB_CACHE.clear()
    sub_ops.SUB_CACHE[0] = {
        "uuid": "sub-zero",
        "name": "Invalid Zero",
        "selected_seasons": [1],
        "raw": {
            "uuid": "sub-zero",
            "name": "Invalid Zero",
            "params": {"selected_seasons": [1]},
        },
    }

    async def _refresh_sub_cache() -> None:
        events.append("refresh")

    async def _notify(event: str, payload: dict[str, object]) -> None:
        events.append(f"notify:{event}:{payload.get('tmdb_id')}:{payload.get('detail')}")

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", _refresh_sub_cache)
    monkeypatch.setattr(sub_ops, "mh_request_json", request)
    monkeypatch.setattr(sub_ops, "notify_mediahelp", _notify)
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_update_subscription_seasons(0, [2])

    assert ok is False
    assert "invalid tmdb_id" in detail
    request.assert_not_called()
    assert sub_ops.SUB_CACHE[0]["selected_seasons"] == [1]
    assert events == [
        "metric:forwardbridge_sub_update_failed",
        "notify:mediahelp_sub_update_failed:0:invalid tmdb_id: 0",
    ]


@pytest.mark.asyncio
async def test_delete_subscription_returns_failure_for_unparseable_tmdb_id(monkeypatch) -> None:
    events: list[str] = []

    async def _refresh_sub_cache() -> None:
        events.append("refresh")

    async def _notify(event: str, payload: dict[str, object]) -> None:
        events.append(f"notify:{event}:{payload.get('tmdb_id')}:{payload.get('detail')}")

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", _refresh_sub_cache)
    monkeypatch.setattr(sub_ops, "notify_mediahelp", _notify)
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_delete_subscription("bad-tmdb")  # type: ignore[arg-type]

    assert ok is False
    assert "invalid tmdb_id" in detail
    assert events == [
        "metric:forwardbridge_sub_delete_failed",
        "notify:mediahelp_sub_delete_failed:bad-tmdb:invalid tmdb_id: bad-tmdb",
    ]


@pytest.mark.asyncio
async def test_delete_subscription_ignores_non_dict_notify_context(monkeypatch) -> None:
    events: list[str] = []
    sub_ops.SUB_CACHE.clear()
    sub_ops.SUB_CACHE[("tv", 1396)] = {
        "uuid": "sub-uuid",
        "name": "Breaking Bad",
        "media_type": "tv",
        "tmdb_id": 1396,
        "selected_seasons": [1],
        "raw": {
            "uuid": "sub-uuid",
            "name": "Breaking Bad",
            "params": {"media_type": "tv", "selected_seasons": [1]},
        },
    }

    async def _notify(event: str, payload: dict[str, object]) -> None:
        events.append(f"notify:{event}:{payload.get('title')}:{payload.get('selected_seasons')}")

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(sub_ops, "_url_subscription_base", lambda: "http://mediahelp.local/api/v1/subscription")
    monkeypatch.setattr(sub_ops, "mh_request_json", AsyncMock(return_value=(200, {"code": 0, "message": "ok"}, None, "deleted")))
    monkeypatch.setattr(sub_ops, "notify_mediahelp", _notify)
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_delete_subscription(1396, ctx_notify=["bad"])  # type: ignore[arg-type]

    assert (ok, detail) == (True, "deleted")
    assert events == [
        "notify:mediahelp_sub_deleted:Breaking Bad:[1]",
        "metric:forwardbridge_sub_delete",
    ]


@pytest.mark.asyncio
async def test_update_subscription_ignores_non_dict_raw_cache_entry(monkeypatch) -> None:
    events: list[str] = []
    captured: dict[str, object] = {}
    sub_ops.SUB_CACHE.clear()
    sub_ops.SUB_CACHE[("tv", 1396)] = {
        "uuid": "sub-uuid",
        "name": "Breaking Bad",
        "media_type": "tv",
        "tmdb_id": 1396,
        "selected_seasons": [1],
        "raw": ["malformed"],
    }

    async def _mh_request_json(*args, **kwargs):  # type: ignore[no-untyped-def]
        captured["json"] = kwargs.get("json")
        return 200, {"code": 0, "message": "ok"}, None, "ok"

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(sub_ops, "_url_subscription_base", lambda: "http://mediahelp.local/api/v1/subscription")
    monkeypatch.setattr(sub_ops, "mh_request_json", _mh_request_json)
    monkeypatch.setattr(sub_ops, "notify_mediahelp", AsyncMock(return_value=None))
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_update_subscription_seasons(1396, [2])

    assert ok is False
    assert "complete remote params required" in detail
    assert captured == {}
    assert sub_ops.SUB_CACHE[("tv", 1396)]["raw"] == ["malformed"]
    assert events == ["metric:forwardbridge_sub_update_failed"]


@pytest.mark.asyncio
async def test_update_subscription_rejects_non_dict_cache_entry(monkeypatch) -> None:
    events: list[str] = []
    request = AsyncMock(return_value=(200, {"code": 0, "message": "ok"}, None, "ok"))
    sub_ops.SUB_CACHE.clear()
    sub_ops.SUB_CACHE[("tv", 1396)] = ["malformed"]  # type: ignore[assignment]

    async def _notify(event: str, payload: dict[str, object]) -> None:
        events.append(f"notify:{event}:{payload.get('title')}:{payload.get('detail')}")

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(sub_ops, "mh_request_json", request)
    monkeypatch.setattr(sub_ops, "notify_mediahelp", _notify)
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_update_subscription_seasons(1396, [2])

    assert ok is False
    assert "subscription for tmdb_id=1396 not found" in detail
    request.assert_not_called()
    assert events == [
        "metric:forwardbridge_sub_update_failed",
        "notify:mediahelp_sub_update_failed::subscription for tmdb_id=1396 not found; identity_unavailable",
    ]


@pytest.mark.asyncio
async def test_delete_subscription_ignores_non_dict_raw_cache_entry(monkeypatch) -> None:
    events: list[str] = []
    captured: dict[str, object] = {}
    sub_ops.SUB_CACHE.clear()
    sub_ops.SUB_CACHE[("tv", 1396)] = {
        "uuid": "sub-uuid",
        "name": "Breaking Bad",
        "media_type": "tv",
        "tmdb_id": 1396,
        "selected_seasons": [1, 2],
        "raw": ["malformed"],
    }

    async def _mh_request_json(method: str, url: str, **kwargs):  # type: ignore[no-untyped-def]
        captured["method"] = method
        captured["url"] = url
        captured["ctx"] = kwargs.get("ctx")
        return 200, {"code": 0, "message": "ok"}, None, "deleted"

    async def _notify(event: str, payload: dict[str, object]) -> None:
        events.append(f"notify:{event}:{payload.get('title')}:{payload.get('media_type')}:{payload.get('selected_seasons')}")

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(sub_ops, "_url_subscription_base", lambda: "http://mediahelp.local/api/v1/subscription")
    monkeypatch.setattr(sub_ops, "mh_request_json", _mh_request_json)
    monkeypatch.setattr(sub_ops, "notify_mediahelp", _notify)
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_delete_subscription(1396)

    assert (ok, detail) == (True, "deleted")
    assert captured == {
        "method": "DELETE",
        "url": "http://mediahelp.local/api/v1/subscription/sub-uuid",
        "ctx": "subscription/delete",
    }
    assert ("tv", 1396) not in sub_ops.SUB_CACHE
    assert events == [
        "notify:mediahelp_sub_deleted:Breaking Bad:tv:[1, 2]",
        "metric:forwardbridge_sub_delete",
    ]


@pytest.mark.asyncio
async def test_delete_subscription_rejects_non_dict_cache_entry(monkeypatch) -> None:
    events: list[str] = []
    request = AsyncMock(return_value=(200, {"code": 0, "message": "ok"}, None, "deleted"))
    sub_ops.SUB_CACHE.clear()
    sub_ops.SUB_CACHE[("tv", 1396)] = ["malformed"]  # type: ignore[assignment]

    async def _notify(event: str, payload: dict[str, object]) -> None:
        events.append(f"notify:{event}:{payload.get('title')}:{payload.get('detail')}")

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(sub_ops, "mh_request_json", request)
    monkeypatch.setattr(sub_ops, "notify_mediahelp", _notify)
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_delete_subscription(1396)

    assert ok is False
    assert "subscription for tmdb_id=1396 not found" in detail
    request.assert_not_called()
    assert events == [
        "metric:forwardbridge_sub_delete_failed",
        "notify:mediahelp_sub_delete_failed::subscription for tmdb_id=1396 not found; identity_unavailable",
    ]


@pytest.mark.asyncio
async def test_delete_subscription_ignores_non_string_media_type(monkeypatch) -> None:
    events: list[str] = []
    sub_ops.SUB_CACHE.clear()
    sub_ops.SUB_CACHE[("tv", 1396)] = {
        "uuid": "sub-uuid",
        "name": "Breaking Bad",
        "media_type": "tv",
        "tmdb_id": 1396,
        "selected_seasons": [1],
        "raw": {
            "uuid": "sub-uuid",
            "name": "Breaking Bad",
            "params": {"media_type": 123, "selected_seasons": [1]},
        },
    }

    async def _notify(event: str, payload: dict[str, object]) -> None:
        events.append(f"notify:{event}:{payload.get('media_type')}:{payload.get('selected_seasons')}")

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(sub_ops, "_url_subscription_base", lambda: "http://mediahelp.local/api/v1/subscription")
    monkeypatch.setattr(sub_ops, "mh_request_json", AsyncMock(return_value=(200, {"code": 0, "message": "ok"}, None, "deleted")))
    monkeypatch.setattr(sub_ops, "notify_mediahelp", _notify)
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_delete_subscription(1396)

    assert (ok, detail) == (True, "deleted")
    assert events == [
        "notify:mediahelp_sub_deleted:tv:[1]",
        "metric:forwardbridge_sub_delete",
    ]


@pytest.mark.asyncio
async def test_delete_subscription_normalizes_selected_seasons_for_notify(monkeypatch) -> None:
    events: list[str] = []
    sub_ops.SUB_CACHE.clear()
    sub_ops.SUB_CACHE[("tv", 1396)] = {
        "uuid": "sub-uuid",
        "name": "Breaking Bad",
        "media_type": "tv",
        "tmdb_id": 1396,
        "selected_seasons": ["S02", 1, "bad"],
        "raw": {
            "uuid": "sub-uuid",
            "name": "Breaking Bad",
            "params": {"media_type": "tv", "selected_seasons": ["S02", 1, "bad"]},
        },
    }

    async def _notify(event: str, payload: dict[str, object]) -> None:
        events.append(f"notify:{event}:{payload.get('selected_seasons')}")

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(sub_ops, "_url_subscription_base", lambda: "http://mediahelp.local/api/v1/subscription")
    monkeypatch.setattr(sub_ops, "mh_request_json", AsyncMock(return_value=(200, {"code": 0, "message": "ok"}, None, "deleted")))
    monkeypatch.setattr(sub_ops, "notify_mediahelp", _notify)
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_delete_subscription(1396)

    assert (ok, detail) == (True, "deleted")
    assert events == [
        "notify:mediahelp_sub_deleted:[1, 2]",
        "metric:forwardbridge_sub_delete",
    ]


@pytest.mark.asyncio
async def test_delete_subscription_prefers_entry_empty_selected_seasons(monkeypatch) -> None:
    events: list[str] = []
    sub_ops.SUB_CACHE.clear()
    sub_ops.SUB_CACHE[("tv", 1396)] = {
        "uuid": "sub-uuid",
        "name": "Breaking Bad",
        "media_type": "tv",
        "tmdb_id": 1396,
        "selected_seasons": [],
        "raw": {
            "uuid": "sub-uuid",
            "name": "Breaking Bad",
            "params": {"media_type": "tv", "selected_seasons": [1]},
        },
    }

    async def _notify(event: str, payload: dict[str, object]) -> None:
        events.append(f"notify:{event}:{payload.get('selected_seasons')}")

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(sub_ops, "_url_subscription_base", lambda: "http://mediahelp.local/api/v1/subscription")
    monkeypatch.setattr(sub_ops, "mh_request_json", AsyncMock(return_value=(200, {"code": 0, "message": "ok"}, None, "deleted")))
    monkeypatch.setattr(sub_ops, "notify_mediahelp", _notify)
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_delete_subscription(1396)

    assert (ok, detail) == (True, "deleted")
    assert events == [
        "notify:mediahelp_sub_deleted:[]",
        "metric:forwardbridge_sub_delete",
    ]


@pytest.mark.asyncio
async def test_update_subscription_normalizes_non_string_request_fields(monkeypatch) -> None:
    captured: dict[str, object] = {}
    sub_ops.SUB_CACHE.clear()
    sub_ops.SUB_CACHE[("tv", 1396)] = {
        "uuid": "sub-uuid",
        "name": "Entry Title",
        "media_type": "tv",
        "tmdb_id": 1396,
        "selected_seasons": [1],
        "raw": {
            "uuid": "sub-uuid",
            "name": 123,
            "cron": ["bad"],
            "params": {"custom_name": 456, "cron": {"bad": "cron"}, "selected_seasons": [1]},
        },
    }

    async def _mh_request_json(*args, **kwargs):  # type: ignore[no-untyped-def]
        captured["json"] = kwargs.get("json")
        return 200, {"code": 0, "message": "ok"}, None, "ok"

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(sub_ops, "_url_subscription_base", lambda: "http://mediahelp.local/api/v1/subscription")
    monkeypatch.setattr(sub_ops, "mh_request_json", _mh_request_json)
    monkeypatch.setattr(sub_ops, "notify_mediahelp", AsyncMock(return_value=None))
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda _name: None)

    ok, detail = await sub_ops.mh_update_subscription_seasons(1396, [2])

    assert (ok, detail) == (True, "ok")
    assert captured["json"] == {
        "name": "Entry Title",
        "cron": "0 */6 * * *",
        "params": {"custom_name": 456, "cron": {"bad": "cron"}, "selected_seasons": [2]},
    }


@pytest.mark.asyncio
async def test_update_subscription_normalizes_new_seasons(monkeypatch) -> None:
    events: list[str] = []
    captured: dict[str, object] = {}
    sub_ops.SUB_CACHE.clear()
    sub_ops.SUB_CACHE[("tv", 1396)] = {
        "uuid": "sub-uuid",
        "name": "Breaking Bad",
        "media_type": "tv",
        "tmdb_id": 1396,
        "selected_seasons": [1],
        "raw": {
            "uuid": "sub-uuid",
            "name": "Breaking Bad",
            "params": {"selected_seasons": [1]},
        },
    }

    async def _mh_request_json(*args, **kwargs):  # type: ignore[no-untyped-def]
        captured["json"] = kwargs.get("json")
        return 200, {"code": 0, "message": "ok"}, None, "ok"

    async def _notify(event: str, payload: dict[str, object]) -> None:
        events.append(f"notify:{event}:{payload.get('selected_seasons')}")

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(sub_ops, "_url_subscription_base", lambda: "http://mediahelp.local/api/v1/subscription")
    monkeypatch.setattr(sub_ops, "mh_request_json", _mh_request_json)
    monkeypatch.setattr(sub_ops, "notify_mediahelp", _notify)
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_update_subscription_seasons(1396, ["S02", 1, "bad"])  # type: ignore[list-item]

    assert (ok, detail) == (True, "ok")
    assert captured["json"] == {
        "name": "Breaking Bad",
        "cron": "0 */6 * * *",
        "params": {"selected_seasons": [1, 2]},
    }
    assert sub_ops.SUB_CACHE[("tv", 1396)]["selected_seasons"] == [1, 2]
    assert sub_ops.SUB_CACHE[("tv", 1396)]["raw"]["params"]["selected_seasons"] == [1, 2]
    assert events == [
        "notify:mediahelp_sub_updated_seasons:[1, 2]",
        "metric:forwardbridge_sub_update",
    ]


@pytest.mark.asyncio
async def test_update_subscription_normalizes_success_notify_title(monkeypatch) -> None:
    events: list[str] = []
    sub_ops.SUB_CACHE.clear()
    sub_ops.SUB_CACHE[("tv", 1396)] = {
        "uuid": "sub-uuid",
        "name": 123,
        "media_type": "tv",
        "selected_seasons": [1],
        "raw": {
            "uuid": "sub-uuid",
            "name": ["bad"],
            "params": {"custom_name": "Custom Title", "selected_seasons": [1]},
        },
    }

    async def _notify(event: str, payload: dict[str, object]) -> None:
        events.append(f"notify:{event}:{payload.get('title')}:{type(payload.get('title')).__name__}")

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(sub_ops, "_url_subscription_base", lambda: "http://mediahelp.local/api/v1/subscription")
    monkeypatch.setattr(sub_ops, "mh_request_json", AsyncMock(return_value=(200, {"code": 0, "message": "ok"}, None, "ok")))
    monkeypatch.setattr(sub_ops, "notify_mediahelp", _notify)
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_update_subscription_seasons(1396, [2])

    assert (ok, detail) == (True, "ok")
    assert events == [
        "notify:mediahelp_sub_updated_seasons:Custom Title:str",
        "metric:forwardbridge_sub_update",
    ]


@pytest.mark.asyncio
async def test_update_subscription_rejects_non_dict_json_response(monkeypatch) -> None:
    events: list[str] = []
    sub_ops.SUB_CACHE.clear()
    sub_ops.SUB_CACHE[("tv", 1396)] = {
        "uuid": "sub-uuid",
        "name": "Breaking Bad",
        "media_type": "tv",
        "tmdb_id": 1396,
        "selected_seasons": [1],
        "raw": {
            "uuid": "sub-uuid",
            "name": "Breaking Bad",
            "params": {"selected_seasons": [1]},
        },
    }

    async def _notify(event: str, payload: dict[str, object]) -> None:
        events.append(f"notify:{event}:{payload.get('title')}:{payload.get('detail')}")

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(sub_ops, "_url_subscription_base", lambda: "http://mediahelp.local/api/v1/subscription")
    monkeypatch.setattr(sub_ops, "mh_request_json", AsyncMock(return_value=(200, ["ok"], None, '["ok"]')))
    monkeypatch.setattr(sub_ops, "notify_mediahelp", _notify)
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_update_subscription_seasons(1396, [2])

    assert (ok, detail) == (False, '["ok"]')
    assert sub_ops.SUB_CACHE[("tv", 1396)]["selected_seasons"] == [1]
    assert events == [
        "metric:forwardbridge_sub_update_failed",
        "notify:mediahelp_sub_update_failed:Breaking Bad:MediaHelp 更新返回格式异常",
    ]


@pytest.mark.asyncio
async def test_update_subscription_non_dict_json_failure_returns_message_when_text_empty(monkeypatch) -> None:
    events: list[str] = []
    sub_ops.SUB_CACHE.clear()
    sub_ops.SUB_CACHE[("tv", 1396)] = {
        "uuid": "sub-uuid",
        "name": "Breaking Bad",
        "media_type": "tv",
        "tmdb_id": 1396,
        "selected_seasons": [1],
        "raw": {
            "uuid": "sub-uuid",
            "name": "Breaking Bad",
            "params": {"selected_seasons": [1]},
        },
    }

    async def _notify(event: str, payload: dict[str, object]) -> None:
        events.append(f"notify:{event}:{payload.get('detail')}")

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(sub_ops, "_url_subscription_base", lambda: "http://mediahelp.local/api/v1/subscription")
    monkeypatch.setattr(sub_ops, "mh_request_json", AsyncMock(return_value=(200, ["ok"], None, "")))
    monkeypatch.setattr(sub_ops, "notify_mediahelp", _notify)
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_update_subscription_seasons(1396, [2])

    assert ok is False
    assert detail == "MediaHelp 更新返回格式异常"
    assert sub_ops.SUB_CACHE[("tv", 1396)]["selected_seasons"] == [1]
    assert events == [
        "metric:forwardbridge_sub_update_failed",
        "notify:mediahelp_sub_update_failed:MediaHelp 更新返回格式异常",
    ]


@pytest.mark.asyncio
async def test_update_subscription_http_failure_returns_message_when_text_empty(monkeypatch) -> None:
    events: list[str] = []
    sub_ops.SUB_CACHE.clear()
    sub_ops.SUB_CACHE[("tv", 1396)] = {
        "uuid": "sub-uuid",
        "name": "Breaking Bad",
        "media_type": "tv",
        "tmdb_id": 1396,
        "selected_seasons": [1],
        "raw": {
            "uuid": "sub-uuid",
            "name": "Breaking Bad",
            "params": {"selected_seasons": [1]},
        },
    }

    async def _notify(event: str, payload: dict[str, object]) -> None:
        events.append(f"notify:{event}:{payload.get('detail')}")

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(sub_ops, "_url_subscription_base", lambda: "http://mediahelp.local/api/v1/subscription")
    monkeypatch.setattr(sub_ops, "mh_request_json", AsyncMock(return_value=(500, {}, None, "")))
    monkeypatch.setattr(sub_ops, "notify_mediahelp", _notify)
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_update_subscription_seasons(1396, [2])

    assert ok is False
    assert detail == "MediaHelp 更新订阅 HTTP 非 200: 500"
    assert sub_ops.SUB_CACHE[("tv", 1396)]["selected_seasons"] == [1]
    assert events == [
        "metric:forwardbridge_sub_update_failed",
        "notify:mediahelp_sub_update_failed:MediaHelp 更新订阅 HTTP 非 200: 500",
    ]


@pytest.mark.asyncio
async def test_update_subscription_non_json_failure_returns_message_when_text_empty(monkeypatch) -> None:
    events: list[str] = []
    sub_ops.SUB_CACHE.clear()
    sub_ops.SUB_CACHE[("tv", 1396)] = {
        "uuid": "sub-uuid",
        "name": "Breaking Bad",
        "media_type": "tv",
        "tmdb_id": 1396,
        "selected_seasons": [1],
        "raw": {
            "uuid": "sub-uuid",
            "name": "Breaking Bad",
            "params": {"selected_seasons": [1]},
        },
    }

    async def _notify(event: str, payload: dict[str, object]) -> None:
        events.append(f"notify:{event}:{payload.get('detail')}")

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(sub_ops, "_url_subscription_base", lambda: "http://mediahelp.local/api/v1/subscription")
    monkeypatch.setattr(sub_ops, "mh_request_json", AsyncMock(return_value=(200, None, "invalid json", "")))
    monkeypatch.setattr(sub_ops, "notify_mediahelp", _notify)
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_update_subscription_seasons(1396, [2])

    assert ok is False
    assert detail == "MediaHelp 更新返回非 JSON"
    assert sub_ops.SUB_CACHE[("tv", 1396)]["selected_seasons"] == [1]
    assert events == [
        "metric:forwardbridge_sub_update_failed",
        "notify:mediahelp_sub_update_failed:MediaHelp 更新返回非 JSON",
    ]


@pytest.mark.asyncio
async def test_update_subscription_treats_200_empty_dict_with_text_as_non_json_failure(monkeypatch) -> None:
    events: list[str] = []
    sub_ops.SUB_CACHE.clear()
    sub_ops.SUB_CACHE[("tv", 1396)] = {
        "uuid": "sub-uuid",
        "name": "Breaking Bad",
        "media_type": "tv",
        "tmdb_id": 1396,
        "selected_seasons": [1],
        "raw": {
            "uuid": "sub-uuid",
            "name": "Breaking Bad",
            "params": {"selected_seasons": [1]},
        },
    }

    async def _notify(event: str, payload: dict[str, object]) -> None:
        events.append(f"notify:{event}:{payload.get('detail')}")

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(sub_ops, "_url_subscription_base", lambda: "http://mediahelp.local/api/v1/subscription")
    monkeypatch.setattr(sub_ops, "mh_request_json", AsyncMock(return_value=(200, {}, None, "<html>oops</html>")))
    monkeypatch.setattr(sub_ops, "notify_mediahelp", _notify)
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_update_subscription_seasons(1396, [2])

    assert ok is False
    assert detail == "<html>oops</html>"
    assert sub_ops.SUB_CACHE[("tv", 1396)]["selected_seasons"] == [1]
    assert events == [
        "metric:forwardbridge_sub_update_failed",
        "notify:mediahelp_sub_update_failed:MediaHelp 更新返回非 JSON",
    ]


@pytest.mark.asyncio
async def test_update_subscription_code_failure_returns_message_when_text_empty(monkeypatch) -> None:
    events: list[str] = []
    sub_ops.SUB_CACHE.clear()
    sub_ops.SUB_CACHE[("tv", 1396)] = {
        "uuid": "sub-uuid",
        "name": "Breaking Bad",
        "media_type": "tv",
        "tmdb_id": 1396,
        "selected_seasons": [1],
        "raw": {
            "uuid": "sub-uuid",
            "name": "Breaking Bad",
            "params": {"selected_seasons": [1]},
        },
    }

    async def _notify(event: str, payload: dict[str, object]) -> None:
        events.append(f"notify:{event}:{payload.get('detail')}")

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(sub_ops, "_url_subscription_base", lambda: "http://mediahelp.local/api/v1/subscription")
    monkeypatch.setattr(sub_ops, "mh_request_json", AsyncMock(return_value=(200, {"code": 5001, "message": "bad"}, None, "")))
    monkeypatch.setattr(sub_ops, "notify_mediahelp", _notify)
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_update_subscription_seasons(1396, [2])

    assert ok is False
    assert detail == "MediaHelp 更新订阅失败: code=5001, message=bad"
    assert sub_ops.SUB_CACHE[("tv", 1396)]["selected_seasons"] == [1]
    assert events == [
        "metric:forwardbridge_sub_update_failed",
        "notify:mediahelp_sub_update_failed:MediaHelp 更新订阅失败: code=5001, message=bad",
    ]


@pytest.mark.asyncio
async def test_update_subscription_treats_non_string_uuid_as_missing(monkeypatch) -> None:
    events: list[str] = []
    request = AsyncMock(return_value=(200, {"code": 0, "message": "ok"}, None, "ok"))
    sub_ops.SUB_CACHE.clear()
    sub_ops.SUB_CACHE[("tv", 1396)] = {
        "uuid": 123,
        "name": "Breaking Bad",
        "media_type": "tv",
        "tmdb_id": 1396,
        "selected_seasons": [1],
        "raw": {
            "uuid": 456,
            "name": "Breaking Bad",
            "params": {"selected_seasons": [1]},
        },
    }

    async def _notify(event: str, payload: dict[str, object]) -> None:
        events.append(f"notify:{event}:{payload.get('title')}:{payload.get('detail')}")

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(sub_ops, "_url_subscription_base", lambda: "http://mediahelp.local/api/v1/subscription")
    monkeypatch.setattr(sub_ops, "mh_request_json", request)
    monkeypatch.setattr(sub_ops, "notify_mediahelp", _notify)
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_update_subscription_seasons(1396, [2])

    assert ok is False
    assert "subscription uuid missing" in detail
    request.assert_not_called()
    assert events == [
        "metric:forwardbridge_sub_update_failed",
        "notify:mediahelp_sub_update_failed:Breaking Bad:subscription uuid missing for tmdb_id=1396",
    ]


@pytest.mark.asyncio
async def test_delete_subscription_normalizes_non_string_title_fields(monkeypatch) -> None:
    events: list[str] = []
    sub_ops.SUB_CACHE.clear()
    sub_ops.SUB_CACHE[("tv", 1396)] = {
        "uuid": "sub-uuid",
        "name": "Entry Title",
        "media_type": "tv",
        "tmdb_id": 1396,
        "selected_seasons": [1],
        "raw": {
            "uuid": "sub-uuid",
            "name": 123,
            "params": {"custom_name": 456, "selected_seasons": [1]},
        },
    }

    async def _notify(event: str, payload: dict[str, object]) -> None:
        events.append(f"notify:{event}:{payload.get('title')}:{type(payload.get('title')).__name__}")

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(sub_ops, "_url_subscription_base", lambda: "http://mediahelp.local/api/v1/subscription")
    monkeypatch.setattr(sub_ops, "mh_request_json", AsyncMock(return_value=(200, {"code": 0, "message": "ok"}, None, "deleted")))
    monkeypatch.setattr(sub_ops, "notify_mediahelp", _notify)
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_delete_subscription(1396)

    assert (ok, detail) == (True, "deleted")
    assert events == [
        "notify:mediahelp_sub_deleted:Entry Title:str",
        "metric:forwardbridge_sub_delete",
    ]


@pytest.mark.asyncio
async def test_delete_subscription_treats_non_string_uuid_as_missing(monkeypatch) -> None:
    events: list[str] = []
    request = AsyncMock(return_value=(200, {"code": 0, "message": "ok"}, None, "deleted"))
    sub_ops.SUB_CACHE.clear()
    sub_ops.SUB_CACHE[("tv", 1396)] = {
        "uuid": 123,
        "name": "Breaking Bad",
        "media_type": "tv",
        "tmdb_id": 1396,
        "selected_seasons": [1],
        "raw": {
            "uuid": 456,
            "name": "Breaking Bad",
            "params": {"media_type": "tv", "selected_seasons": [1]},
        },
    }

    async def _notify(event: str, payload: dict[str, object]) -> None:
        events.append(f"notify:{event}:{payload.get('title')}:{payload.get('detail')}")

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(sub_ops, "_url_subscription_base", lambda: "http://mediahelp.local/api/v1/subscription")
    monkeypatch.setattr(sub_ops, "mh_request_json", request)
    monkeypatch.setattr(sub_ops, "notify_mediahelp", _notify)
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_delete_subscription(1396)

    assert ok is False
    assert "subscription uuid missing" in detail
    request.assert_not_called()
    assert ("tv", 1396) in sub_ops.SUB_CACHE
    assert events == [
        "metric:forwardbridge_sub_delete_failed",
        "notify:mediahelp_sub_delete_failed:Breaking Bad:subscription uuid missing for tmdb_id=1396",
    ]


@pytest.mark.asyncio
async def test_delete_subscription_rejects_non_dict_json_response(monkeypatch) -> None:
    events: list[str] = []
    sub_ops.SUB_CACHE.clear()
    sub_ops.SUB_CACHE[("tv", 1396)] = {
        "uuid": "sub-uuid",
        "name": "Breaking Bad",
        "media_type": "tv",
        "tmdb_id": 1396,
        "selected_seasons": [1],
        "raw": {
            "uuid": "sub-uuid",
            "name": "Breaking Bad",
            "params": {"media_type": "tv", "selected_seasons": [1]},
        },
    }

    async def _notify(event: str, payload: dict[str, object]) -> None:
        events.append(f"notify:{event}:{payload.get('title')}:{payload.get('detail')}")

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(sub_ops, "_url_subscription_base", lambda: "http://mediahelp.local/api/v1/subscription")
    monkeypatch.setattr(sub_ops, "mh_request_json", AsyncMock(return_value=(200, ["deleted"], None, '["deleted"]')))
    monkeypatch.setattr(sub_ops, "notify_mediahelp", _notify)
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_delete_subscription(1396)

    assert (ok, detail) == (False, '["deleted"]')
    assert ("tv", 1396) in sub_ops.SUB_CACHE
    assert events == [
        "metric:forwardbridge_sub_delete_failed",
        "notify:mediahelp_sub_delete_failed:Breaking Bad:MediaHelp 删除返回格式异常",
    ]


@pytest.mark.asyncio
async def test_delete_subscription_non_dict_json_failure_returns_message_when_text_empty(monkeypatch) -> None:
    events: list[str] = []
    sub_ops.SUB_CACHE.clear()
    sub_ops.SUB_CACHE[("tv", 1396)] = {
        "uuid": "sub-uuid",
        "name": "Breaking Bad",
        "media_type": "tv",
        "tmdb_id": 1396,
        "selected_seasons": [1],
        "raw": {
            "uuid": "sub-uuid",
            "name": "Breaking Bad",
            "params": {"media_type": "tv", "selected_seasons": [1]},
        },
    }

    async def _notify(event: str, payload: dict[str, object]) -> None:
        events.append(f"notify:{event}:{payload.get('detail')}")

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(sub_ops, "_url_subscription_base", lambda: "http://mediahelp.local/api/v1/subscription")
    monkeypatch.setattr(sub_ops, "mh_request_json", AsyncMock(return_value=(200, ["deleted"], None, "")))
    monkeypatch.setattr(sub_ops, "notify_mediahelp", _notify)
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_delete_subscription(1396)

    assert ok is False
    assert detail == "MediaHelp 删除返回格式异常"
    assert ("tv", 1396) in sub_ops.SUB_CACHE
    assert events == [
        "metric:forwardbridge_sub_delete_failed",
        "notify:mediahelp_sub_delete_failed:MediaHelp 删除返回格式异常",
    ]


@pytest.mark.asyncio
async def test_delete_subscription_http_failure_returns_message_when_text_empty(monkeypatch) -> None:
    events: list[str] = []
    sub_ops.SUB_CACHE.clear()
    sub_ops.SUB_CACHE[("tv", 1396)] = {
        "uuid": "sub-uuid",
        "name": "Breaking Bad",
        "media_type": "tv",
        "tmdb_id": 1396,
        "selected_seasons": [1],
        "raw": {
            "uuid": "sub-uuid",
            "name": "Breaking Bad",
            "params": {"media_type": "tv", "selected_seasons": [1]},
        },
    }

    async def _notify(event: str, payload: dict[str, object]) -> None:
        events.append(f"notify:{event}:{payload.get('detail')}")

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(sub_ops, "_url_subscription_base", lambda: "http://mediahelp.local/api/v1/subscription")
    monkeypatch.setattr(sub_ops, "mh_request_json", AsyncMock(return_value=(500, {}, None, "")))
    monkeypatch.setattr(sub_ops, "notify_mediahelp", _notify)
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_delete_subscription(1396)

    assert ok is False
    assert detail == "MediaHelp 删除订阅 HTTP 非 200: 500"
    assert ("tv", 1396) in sub_ops.SUB_CACHE
    assert events == [
        "metric:forwardbridge_sub_delete_failed",
        "notify:mediahelp_sub_delete_failed:MediaHelp 删除订阅 HTTP 非 200: 500",
    ]


@pytest.mark.asyncio
async def test_delete_subscription_non_json_failure_returns_message_when_text_empty(monkeypatch) -> None:
    events: list[str] = []
    sub_ops.SUB_CACHE.clear()
    sub_ops.SUB_CACHE[("tv", 1396)] = {
        "uuid": "sub-uuid",
        "name": "Breaking Bad",
        "media_type": "tv",
        "tmdb_id": 1396,
        "selected_seasons": [1],
        "raw": {
            "uuid": "sub-uuid",
            "name": "Breaking Bad",
            "params": {"media_type": "tv", "selected_seasons": [1]},
        },
    }

    async def _notify(event: str, payload: dict[str, object]) -> None:
        events.append(f"notify:{event}:{payload.get('detail')}")

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(sub_ops, "_url_subscription_base", lambda: "http://mediahelp.local/api/v1/subscription")
    monkeypatch.setattr(sub_ops, "mh_request_json", AsyncMock(return_value=(200, None, "invalid json", "")))
    monkeypatch.setattr(sub_ops, "notify_mediahelp", _notify)
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_delete_subscription(1396)

    assert ok is False
    assert detail == "MediaHelp 删除返回非 JSON"
    assert ("tv", 1396) in sub_ops.SUB_CACHE
    assert events == [
        "metric:forwardbridge_sub_delete_failed",
        "notify:mediahelp_sub_delete_failed:MediaHelp 删除返回非 JSON",
    ]


@pytest.mark.asyncio
async def test_delete_subscription_treats_200_empty_dict_with_text_as_non_json_failure(monkeypatch) -> None:
    events: list[str] = []
    sub_ops.SUB_CACHE.clear()
    sub_ops.SUB_CACHE[("tv", 1396)] = {
        "uuid": "sub-uuid",
        "name": "Breaking Bad",
        "media_type": "tv",
        "tmdb_id": 1396,
        "selected_seasons": [1],
        "raw": {
            "uuid": "sub-uuid",
            "name": "Breaking Bad",
            "params": {"media_type": "tv", "selected_seasons": [1]},
        },
    }

    async def _notify(event: str, payload: dict[str, object]) -> None:
        events.append(f"notify:{event}:{payload.get('detail')}")

    monkeypatch.setattr(sub_ops, "refresh_sub_cache", AsyncMock(return_value=None))
    monkeypatch.setattr(sub_ops, "_url_subscription_base", lambda: "http://mediahelp.local/api/v1/subscription")
    monkeypatch.setattr(sub_ops, "mh_request_json", AsyncMock(return_value=(200, {}, None, "<html>oops</html>")))
    monkeypatch.setattr(sub_ops, "notify_mediahelp", _notify)
    monkeypatch.setattr(sub_ops.metrics, "inc", lambda name: events.append(f"metric:{name}"))

    ok, detail = await sub_ops.mh_delete_subscription(1396)

    assert ok is False
    assert detail == "<html>oops</html>"
    assert ("tv", 1396) in sub_ops.SUB_CACHE
    assert events == [
        "metric:forwardbridge_sub_delete_failed",
        "notify:mediahelp_sub_delete_failed:MediaHelp 删除返回非 JSON",
    ]


@pytest.fixture(autouse=True)
def isolated_verified_remote(monkeypatch, tmp_path):
    from forward_bridge import subscription_coordination, subscription_receipts, subscription_state_repo

    monkeypatch.setattr(subscription_coordination, "coordination_root", lambda: tmp_path)
    monkeypatch.setattr(subscription_receipts, "coordination_root", lambda: tmp_path)

    async def strict_refresh():
        # These tests isolate mutation HTTP/notification behavior after a verified list.
        return dict(sub_ops.SUB_CACHE)

    monkeypatch.setattr(subscription_state_repo, "refresh_sub_cache_strict", strict_refresh)
    sub_ops.SUB_CACHE.clear()
    yield
    sub_ops.SUB_CACHE.clear()
