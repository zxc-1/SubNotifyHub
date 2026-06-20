from __future__ import annotations

from types import SimpleNamespace

import pytest


@pytest.mark.asyncio
async def test_tmdb_http_get_json_closes_retry_response(monkeypatch) -> None:
    from integrations.tmdb_match import client as tmdb_client

    class _Response:
        status_code = 200
        text = '{"ok": true}'
        closed = False

        def json(self) -> dict[str, bool]:
            return {"ok": True}

        async def aclose(self) -> None:
            self.closed = True

    response = _Response()

    async def _fake_request(*_args, **_kwargs):
        return response

    tmdb_client._HTTP_RAW_CACHE.clear()
    async with tmdb_client._state().inflight_lock:
        tmdb_client._state().inflight.clear()
    monkeypatch.setattr(tmdb_client, "get_settings", lambda: SimpleNamespace(TMDB_HTTP_CONCURRENCY=1))
    monkeypatch.setattr(tmdb_client, "async_request_with_retry", _fake_request)

    status, data, snip = await tmdb_client._http_get_json_with_retry(
        None,
        "https://api.example.invalid/tmdb",
        params={"q": "close-response"},
    )

    assert status == 200
    assert data == {"ok": True}
    assert snip == '{"ok": true}'
    assert response.closed is True
