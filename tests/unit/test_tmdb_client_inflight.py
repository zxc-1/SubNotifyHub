from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from integrations.tmdb_match import client as tmdb_client


@pytest.mark.asyncio
async def test_http_inflight_waiter_cancellation_does_not_start_duplicate_request(monkeypatch: pytest.MonkeyPatch) -> None:
    tmdb_client._HTTP_RAW_CACHE.clear()
    tmdb_client._state().inflight.clear()
    first_started = asyncio.Event()
    release = asyncio.Event()
    call_count = 0

    class _Response:
        status_code = 200
        text = '{"ok": true}'

        def json(self) -> dict[str, bool]:
            return {"ok": True}

    async def _request_with_retry(*_args: Any, **_kwargs: Any) -> _Response:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            first_started.set()
        await release.wait()
        return _Response()

    monkeypatch.setattr(tmdb_client, "async_request_with_retry", _request_with_retry)
    monkeypatch.setattr(tmdb_client, "get_settings", lambda: SimpleNamespace(TMDB_HTTP_CONCURRENCY=8))

    owner = asyncio.create_task(tmdb_client._http_get_json_with_retry(None, "https://tmdb.test/search", params={"q": "same"}))
    await first_started.wait()

    waiter = asyncio.create_task(tmdb_client._http_get_json_with_retry(None, "https://tmdb.test/search", params={"q": "same"}))
    await asyncio.sleep(0)
    waiter.cancel()
    await asyncio.sleep(0.05)

    try:
        assert call_count == 1
    finally:
        release.set()
        owner_result, waiter_result = await asyncio.gather(owner, waiter, return_exceptions=True)

    assert owner_result == (200, {"ok": True}, '{"ok": true}')
    assert isinstance(waiter_result, asyncio.CancelledError)


@pytest.mark.asyncio
async def test_fetch_tv_season_episode_count_waiter_cancellation_does_not_start_duplicate_request(monkeypatch: pytest.MonkeyPatch) -> None:
    tmdb_client._SEASON_CACHE.clear()
    tmdb_client._state().inflight.clear()
    first_started = asyncio.Event()
    release = asyncio.Event()
    call_count = 0

    class _Response:
        status_code = 200
        text = '{"episode_count": 12}'

        def json(self) -> dict[str, int]:
            return {"episode_count": 12}

    class _HTTPClient:
        pass

    class _KVStore:
        async def get_json(self, _key: str) -> None:
            return None

        async def set_json(self, _key: str, _value: Any, *, ttl_sec: int | None = None) -> None:
            return None

    async def _request_with_retry(*_args: Any, **_kwargs: Any) -> _Response:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            first_started.set()
        await release.wait()
        return _Response()

    monkeypatch.setattr(tmdb_client, "async_request_with_retry", _request_with_retry)
    monkeypatch.setattr(tmdb_client, "get_settings", lambda: SimpleNamespace(TMDB_API_KEY="token", TMDB_HTTP_CONCURRENCY=8))

    async def _get_http_client() -> _HTTPClient:
        return _HTTPClient()

    monkeypatch.setattr(tmdb_client, "get_http_client", _get_http_client)
    monkeypatch.setattr(tmdb_client, "get_kv_store_async", lambda: _KVStore())
    monkeypatch.setattr(
        tmdb_client,
        "get_tmdb_match_runtime",
        lambda: SimpleNamespace(build_api_url=lambda path: f"https://tmdb.test{path}", timeout_s=5.0, retry_max_attempts=2, retry_backoff=(0.0, 0.0)),
    )

    owner = asyncio.create_task(tmdb_client.fetch_tv_season_episode_count(1001, 1, language="en-US", region="US"))
    await asyncio.wait_for(first_started.wait(), timeout=1)

    waiter = asyncio.create_task(tmdb_client.fetch_tv_season_episode_count(1001, 1, language="en-US", region="US"))
    await asyncio.sleep(0)
    waiter.cancel()
    await asyncio.sleep(0.05)

    third_waiter = asyncio.create_task(tmdb_client.fetch_tv_season_episode_count(1001, 1, language="en-US", region="US"))
    await asyncio.sleep(0.05)

    try:
        assert call_count == 1
    finally:
        release.set()
        owner_result, waiter_result, third_waiter_result = await asyncio.gather(owner, waiter, third_waiter, return_exceptions=True)

    assert owner_result == 12
    assert isinstance(waiter_result, asyncio.CancelledError)
    assert third_waiter_result == 12
