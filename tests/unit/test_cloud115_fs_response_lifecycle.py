from __future__ import annotations

from typing import Any

import pytest

from integrations import cloud115_fs_flow


class _Response:
    def __init__(self, status_code: int, events: list[str], *, payload: dict[str, Any] | None = None) -> None:
        self.status_code = status_code
        self._events = events
        self._payload = payload or {}
        self.close_calls = 0

    def json(self) -> dict[str, Any]:
        return self._payload

    async def aclose(self) -> None:
        self.close_calls += 1
        self._events.append("close")


@pytest.mark.asyncio
async def test_request_post_then_get_closes_405_response_before_retry() -> None:
    events: list[str] = []
    first = _Response(405, events)
    second = _Response(200, events)

    class _HTTP:
        async def post(self, *_args: Any, **_kwargs: Any) -> _Response:
            events.append("post")
            return first

        async def get(self, *_args: Any, **_kwargs: Any) -> _Response:
            events.append("get")
            return second

    result = await cloud115_fs_flow._request_post_then_get(_HTTP(), {"cid": 0}, {"Cookie": "UID=1"})

    assert result is second
    assert first.close_calls == 1
    assert events == ["post", "close", "get"]


@pytest.mark.asyncio
async def test_retry_get_on_body_405_closes_response_before_retry() -> None:
    events: list[str] = []
    first = _Response(200, events, payload={"state": 0, "errno": "980005", "error": "405 method not allowed"})
    second = _Response(200, events, payload={"state": True})

    class _HTTP:
        async def get(self, *_args: Any, **_kwargs: Any) -> _Response:
            events.append("get")
            return second

    result = await cloud115_fs_flow._retry_get_on_body_405(
        _HTTP(),
        first,
        {"cid": 0},
        {"Cookie": "UID=1"},
        cid=0,
        offset=0,
        limit=50,
    )

    assert result is second
    assert first.close_calls == 1
    assert events == ["close", "get"]


@pytest.mark.asyncio
async def test_perform_fs_request_closes_payload_405_response_before_post_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    events: list[str] = []
    initial = _Response(200, events, payload={"state": 0, "errno": "980005", "error": "405 method not allowed"})
    fallback_get = _Response(200, events, payload={"state": 0, "errno": "980005", "error": "405 method not allowed"})
    final = _Response(200, events, payload={"state": True, "data": []})

    class _HTTP:
        def __init__(self) -> None:
            self.post_calls = 0

        async def post(self, *_args: Any, **_kwargs: Any) -> _Response:
            self.post_calls += 1
            events.append(f"post-{self.post_calls}")
            return initial if self.post_calls == 1 else final

        async def get(self, *_args: Any, **_kwargs: Any) -> _Response:
            events.append("get")
            return fallback_get

    http = _HTTP()

    async def fake_get_http_client() -> _HTTP:
        return http

    import core.http

    monkeypatch.setattr(core.http, "get_http_client", fake_get_http_client)

    result = await cloud115_fs_flow._perform_fs_request(type("Client", (), {"cookie_str": "UID=1"})(), {"cid": 0}, cid=0, offset=0, limit=50)

    assert result == {"state": True, "data": []}
    assert initial.close_calls == 1
    assert fallback_get.close_calls == 1
    assert events == ["post-1", "close", "get", "close", "post-2"]
