from __future__ import annotations

import pytest

from core.http.retry import async_request_with_retry, async_request_with_retry_json


class _FakeResponse:
    def __init__(self, *, status_code: int = 200, text: str = "ok", content: bytes = b"ok") -> None:
        self.status_code = status_code
        self.headers: dict[str, str] = {}
        self.text = text
        self.content = content
        self.closed = False

    def json(self) -> object:
        raise ValueError("bad json")

    async def aclose(self) -> None:
        self.closed = True


class _FakeClient:
    def __init__(self, response: _FakeResponse) -> None:
        self.response = response
        self.calls = 0

    async def request(self, *_args, **_kwargs) -> _FakeResponse:  # type: ignore[no-untyped-def]
        self.calls += 1
        return self.response


@pytest.mark.asyncio
async def test_async_request_with_retry_json_returns_none_for_bad_json() -> None:
    response = _FakeResponse(text="not-json")
    client = _FakeClient(response)

    status_code, data, snip = await async_request_with_retry_json(client, "GET", "https://example.invalid/api", text_snip_len=8)

    assert status_code == 200
    assert data is None
    assert snip == "not-json"
    assert response.closed is True


@pytest.mark.asyncio
async def test_async_request_with_retry_zero_attempts_still_sends_once() -> None:
    response = _FakeResponse(text="ok")
    client = _FakeClient(response)

    result = await async_request_with_retry(client, "GET", "https://example.invalid/api", max_attempts=0)

    assert result is response
    assert client.calls == 1
