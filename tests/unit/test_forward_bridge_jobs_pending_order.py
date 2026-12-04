from __future__ import annotations

from types import SimpleNamespace

import httpx
import pytest

from forward_bridge.models import ForwardSubscribePayload


@pytest.mark.asyncio
async def test_ensure_sub_job_refreshes_cache_before_clearing_pending(monkeypatch) -> None:
    from forward_bridge import jobs

    events: list[str] = []

    class _State:
        async def clear_pending(self, key):  # type: ignore[no-untyped-def]
            events.append(f"clear:{key}")

    async def ensure_mediahelp_subscription_from_payload(payload):  # type: ignore[no-untyped-def]
        events.append(f"ensure:{payload.tmdbid}")
        return True, "ok"

    async def refresh_sub_cache(*, force: bool = False) -> None:
        events.append(f"refresh:{force}")

    def create_task_logged(coro, *, name, log):  # type: ignore[no-untyped-def]
        del name, log
        events.append("schedule_refresh")
        coro.close()

    routes_module = SimpleNamespace(
        _pending_key=lambda tmdb_id, season, media_type="": (int(tmdb_id), season, media_type) if media_type else (int(tmdb_id), season),
        ensure_mediahelp_subscription_from_payload=ensure_mediahelp_subscription_from_payload,
        refresh_sub_cache=refresh_sub_cache,
        create_task_logged=create_task_logged,
        _STATE=_State(),
        notify_mediahelp=lambda *_args, **_kwargs: None,
        biz=SimpleNamespace(
            warn_once=lambda *_args, **_kwargs: None,
            fail=lambda *_args, **_kwargs: None,
        ),
    )
    monkeypatch.setattr(jobs, "_routes_module", lambda: routes_module)

    await jobs.ensure_sub_job(
        ForwardSubscribePayload(tmdbid="1396", name="Breaking Bad", type="tv", season=2),
        1396,
        2,
    )

    assert events == ["ensure:1396", "refresh:True", "clear:(1396, 2, 'tv')"]


@pytest.mark.asyncio
async def test_ensure_unsub_job_refreshes_cache_before_clearing_pending(monkeypatch) -> None:
    from forward_bridge import jobs

    events: list[str] = []

    class _State:
        async def clear_pending(self, key):  # type: ignore[no-untyped-def]
            events.append(f"clear:{key}")

    async def unsubscribe_with_season(tmdb_id: int, season: int, *, media_type: str = "") -> dict[str, object]:
        events.append(f"unsubscribe:{tmdb_id}:{season}")
        return {"ok": True, "detail": "ok"}

    async def refresh_sub_cache(*, force: bool = False) -> None:
        events.append(f"refresh:{force}")

    def create_task_logged(coro, *, name, log):  # type: ignore[no-untyped-def]
        del name, log
        events.append("schedule_refresh")
        coro.close()

    routes_module = SimpleNamespace(
        _pending_key=lambda tmdb_id, season, media_type="": (int(tmdb_id), season, media_type) if media_type else (int(tmdb_id), season),
        unsubscribe_with_season=unsubscribe_with_season,
        mh_delete_subscription=lambda tmdb_id: (True, "ok"),
        refresh_sub_cache=refresh_sub_cache,
        create_task_logged=create_task_logged,
        _STATE=_State(),
        notify_mediahelp=lambda *_args, **_kwargs: None,
        biz=SimpleNamespace(
            warn_once=lambda *_args, **_kwargs: None,
            fail=lambda *_args, **_kwargs: None,
        ),
    )
    monkeypatch.setattr(jobs, "_routes_module", lambda: routes_module)

    await jobs.ensure_unsub_job(1396, 2)

    assert events == ["unsubscribe:1396:2", "refresh:True", "clear:(1396, 2)"]


@pytest.mark.asyncio
async def test_ensure_sub_job_keeps_pending_when_cache_refresh_http_error(monkeypatch) -> None:
    from forward_bridge import jobs

    events: list[str] = []

    class _State:
        async def clear_pending(self, key):  # type: ignore[no-untyped-def]
            events.append(f"clear:{key}")

    async def ensure_mediahelp_subscription_from_payload(payload):  # type: ignore[no-untyped-def]
        events.append(f"ensure:{payload.tmdbid}")
        return True, "ok"

    async def refresh_sub_cache(*, force: bool = False) -> None:
        events.append(f"refresh:{force}")
        raise httpx.ReadTimeout("boom")

    async def notify_mediahelp(event: str, payload):  # type: ignore[no-untyped-def]
        events.append(f"notify:{event}:{payload}")

    routes_module = SimpleNamespace(
        _pending_key=lambda tmdb_id, season, media_type="": (int(tmdb_id), season, media_type) if media_type else (int(tmdb_id), season),
        ensure_mediahelp_subscription_from_payload=ensure_mediahelp_subscription_from_payload,
        refresh_sub_cache=refresh_sub_cache,
        _STATE=_State(),
        notify_mediahelp=notify_mediahelp,
        biz=SimpleNamespace(
            warn_once=lambda *_args, **_kwargs: events.append("warn_refresh"),
            fail=lambda *_args, **_kwargs: events.append("fail"),
        ),
    )
    monkeypatch.setattr(jobs, "_routes_module", lambda: routes_module)

    await jobs.ensure_sub_job(
        ForwardSubscribePayload(tmdbid="1396", name="Breaking Bad", type="tv", season=2),
        1396,
        2,
    )

    assert events == ["ensure:1396", "refresh:True", "warn_refresh"]


@pytest.mark.asyncio
async def test_ensure_sub_job_ignores_failed_failure_notification(monkeypatch) -> None:
    from forward_bridge import jobs

    events: list[str] = []

    class _State:
        async def clear_pending(self, key):  # type: ignore[no-untyped-def]
            events.append(f"clear:{key}")

    async def ensure_mediahelp_subscription_from_payload(payload):  # type: ignore[no-untyped-def]
        events.append(f"ensure:{payload.tmdbid}")
        return False, "mediahelp down"

    async def notify_mediahelp(event: str, payload):  # type: ignore[no-untyped-def]
        events.append(f"notify:{event}:{payload.get('detail')}")
        raise RuntimeError("notify backend unavailable")

    routes_module = SimpleNamespace(
        _pending_key=lambda tmdb_id, season, media_type="": (int(tmdb_id), season, media_type) if media_type else (int(tmdb_id), season),
        ensure_mediahelp_subscription_from_payload=ensure_mediahelp_subscription_from_payload,
        refresh_sub_cache=lambda *args, **kwargs: events.append("refresh_unexpected"),
        _STATE=_State(),
        notify_mediahelp=notify_mediahelp,
        biz=SimpleNamespace(
            warn_once=lambda *_args, **_kwargs: events.append("warn_notify"),
            fail=lambda *_args, **_kwargs: events.append("fail_unexpected"),
        ),
    )
    monkeypatch.setattr(jobs, "_routes_module", lambda: routes_module)

    await jobs.ensure_sub_job(
        ForwardSubscribePayload(tmdbid="1396", name="Breaking Bad", type="tv", season=2),
        1396,
        2,
    )

    assert events == [
        "ensure:1396",
        "clear:(1396, 2, 'tv')",
        "notify:forward_subscribe_failed:mediahelp down",
        "warn_notify",
    ]


@pytest.mark.asyncio
async def test_ensure_sub_job_ignores_clear_pending_runtime_error_after_success(monkeypatch) -> None:
    from forward_bridge import jobs

    events: list[str] = []

    class _State:
        async def clear_pending(self, key):  # type: ignore[no-untyped-def]
            events.append(f"clear:{key}")
            raise RuntimeError("pending store unavailable")

    async def ensure_mediahelp_subscription_from_payload(payload):  # type: ignore[no-untyped-def]
        events.append(f"ensure:{payload.tmdbid}")
        return True, "ok"

    async def refresh_sub_cache(*, force: bool = False) -> None:
        events.append(f"refresh:{force}")

    routes_module = SimpleNamespace(
        _pending_key=lambda tmdb_id, season, media_type="": (int(tmdb_id), season, media_type) if media_type else (int(tmdb_id), season),
        ensure_mediahelp_subscription_from_payload=ensure_mediahelp_subscription_from_payload,
        refresh_sub_cache=refresh_sub_cache,
        _STATE=_State(),
        notify_mediahelp=lambda *_args, **_kwargs: events.append("notify_unexpected"),
        biz=SimpleNamespace(
            warn_once=lambda *_args, **_kwargs: events.append("warn_clear"),
            fail=lambda *_args, **_kwargs: events.append("fail_unexpected"),
        ),
    )
    monkeypatch.setattr(jobs, "_routes_module", lambda: routes_module)

    await jobs.ensure_sub_job(
        ForwardSubscribePayload(tmdbid="1396", name="Breaking Bad", type="tv", season=2),
        1396,
        2,
    )

    assert events == ["ensure:1396", "refresh:True", "clear:(1396, 2, 'tv')", "warn_clear"]


@pytest.mark.asyncio
async def test_ensure_unsub_job_keeps_pending_when_cache_refresh_http_error(monkeypatch) -> None:
    from forward_bridge import jobs

    events: list[str] = []

    class _State:
        async def clear_pending(self, key):  # type: ignore[no-untyped-def]
            events.append(f"clear:{key}")

    async def unsubscribe_with_season(tmdb_id: int, season: int, *, media_type: str = "") -> dict[str, object]:
        events.append(f"unsubscribe:{tmdb_id}:{season}")
        return {"ok": True, "detail": "ok"}

    async def refresh_sub_cache(*, force: bool = False) -> None:
        events.append(f"refresh:{force}")
        raise httpx.ReadTimeout("boom")

    async def notify_mediahelp(event: str, payload):  # type: ignore[no-untyped-def]
        events.append(f"notify:{event}:{payload}")

    routes_module = SimpleNamespace(
        _pending_key=lambda tmdb_id, season, media_type="": (int(tmdb_id), season, media_type) if media_type else (int(tmdb_id), season),
        unsubscribe_with_season=unsubscribe_with_season,
        mh_delete_subscription=lambda tmdb_id: (True, "ok"),
        refresh_sub_cache=refresh_sub_cache,
        _STATE=_State(),
        notify_mediahelp=notify_mediahelp,
        biz=SimpleNamespace(
            warn_once=lambda *_args, **_kwargs: events.append("warn_refresh"),
            fail=lambda *_args, **_kwargs: events.append("fail"),
        ),
    )
    monkeypatch.setattr(jobs, "_routes_module", lambda: routes_module)

    await jobs.ensure_unsub_job(1396, 2)

    assert events == ["unsubscribe:1396:2", "refresh:True", "warn_refresh"]
