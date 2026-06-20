from __future__ import annotations

from typing import Any

import pytest

from forward_bridge import endpoints


@pytest.mark.asyncio
async def test_mh_execute_subscription_ignores_response_close_oserror(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeResponse:
        status_code = 200
        text = '{"code":0,"message":"executed"}'

        def __init__(self) -> None:
            self.close_calls = 0

        async def aclose(self) -> None:
            self.close_calls += 1
            raise OSError("close failed")

    resp = FakeResponse()

    async def fake_mh_request(method: str, url: str, **kwargs: Any) -> FakeResponse:
        assert method == "POST"
        assert url == "execute-url:sub-123"
        assert kwargs["timeout"] == 30
        return resp

    monkeypatch.setattr(endpoints, "build_subscription_execute_url", lambda uuid: f"execute-url:{uuid}")
    monkeypatch.setattr(endpoints, "mh_request", fake_mh_request)
    monkeypatch.setattr(endpoints, "safe_json", lambda *_args, **_kwargs: ({"code": 0, "message": "executed"}, None))

    ok, detail = await endpoints.mh_execute_subscription("sub-123")

    assert ok is True
    assert detail == "executed"
    assert resp.close_calls == 1


@pytest.mark.asyncio
async def test_mh_request_text_ignores_response_close_oserror(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeResponse:
        status_code = 202
        text = "hello from mediahelp"

        def __init__(self) -> None:
            self.close_calls = 0

        async def aclose(self) -> None:
            self.close_calls += 1
            raise OSError("close failed")

    resp = FakeResponse()

    async def fake_mh_request(method: str, url: str, **kwargs: Any) -> FakeResponse:
        assert method == "GET"
        assert url == "/api/demo"
        assert kwargs["timeout"] == 15.0
        return resp

    monkeypatch.setattr(endpoints, "mh_request", fake_mh_request)

    status, text, snip = await endpoints.mh_request_text("GET", "/api/demo", text_snip_len=5)

    assert status == 202
    assert text == "hello from mediahelp"
    assert snip == "hello…"
    assert resp.close_calls == 1
