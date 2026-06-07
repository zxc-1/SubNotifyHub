from __future__ import annotations

from types import SimpleNamespace

from starlette.requests import Request

import core.webhook_security as webhook_security


def _request() -> Request:
    return Request({"type": "http", "method": "POST", "path": "/notify/mediahelp", "headers": [], "query_string": b"", "client": ("127.0.0.1", 12345)})


def test_verify_mediahelp_notify_allows_forward_public_notify_setting(monkeypatch) -> None:
    monkeypatch.setattr(
        webhook_security,
        "get_settings",
        lambda: SimpleNamespace(MEDIAHELP_TOKEN="", FORWARD_BRIDGE_ALLOW_PUBLIC_NOTIFY=True),
    )

    webhook_security.verify_mediahelp_notify(_request(), None)
