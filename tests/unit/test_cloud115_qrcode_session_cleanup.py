from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

from integrations.cloud115 import qrcode


class _Headers:
    def get_list(self, name: str):
        return ["UID=1; Path=/", "CID=2; Path=/", "SEID=3; Path=/", "KID=4; Path=/"] if name.lower() == "set-cookie" else []

    def get(self, name: str, default=None):
        return default


class _Response:
    def __init__(self):
        self.headers = _Headers()
        self.cookies = {}

    def raise_for_status(self):
        return None

    async def aclose(self):
        return None


def test_exchange_qrcode_for_cookie_clears_session_when_set_cookie_succeeds(monkeypatch) -> None:
    async def _fake_async_request_with_retry(*args, **kwargs):
        return _Response()

    async def _fake_get_http_client():
        return object()

    monkeypatch.setattr(qrcode, "async_request_with_retry", _fake_async_request_with_retry)
    monkeypatch.setattr(qrcode, "get_http_client", _fake_get_http_client)
    qrcode.QR_SESSIONS.clear()
    qrcode.QR_SESSIONS["uid-1"] = qrcode.QRSession(uid="uid-1", time_str="t", sign="s", created_at=time.time(), app="web")

    cookie = asyncio.run(qrcode.exchange_qrcode_for_cookie("uid-1"))

    assert cookie == "UID=1;CID=2;SEID=3;KID=4"
    assert "uid-1" not in qrcode.QR_SESSIONS


def test_get_json_closes_response_when_status_raise_fails(monkeypatch) -> None:
    closed = {"value": False}

    class _FailingResponse:
        def raise_for_status(self):
            raise RuntimeError("bad status")

        async def aclose(self):
            closed["value"] = True

    async def _fake_async_request_with_retry(*args, **kwargs):
        return _FailingResponse()

    monkeypatch.setattr(qrcode, "async_request_with_retry", _fake_async_request_with_retry)
    monkeypatch.setattr(
        qrcode,
        "get_cloud115_runtime",
        lambda: SimpleNamespace(cloud115_timeout_s=1.0, retry_max_attempts=1, retry_backoff=0.0),
    )

    async def _run() -> None:
        try:
            await qrcode._get_json(object(), "https://example.invalid/api")  # type: ignore[arg-type]
        except RuntimeError:
            return
        raise AssertionError("expected status failure")

    asyncio.run(_run())

    assert closed["value"] is True
