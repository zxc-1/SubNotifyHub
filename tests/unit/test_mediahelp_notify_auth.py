from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from core import webhook_security


def _request() -> Request:
    return Request(
        {
            "type": "http",
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/notify/mediahelp",
            "raw_path": b"/notify/mediahelp",
            "query_string": b"",
            "headers": [],
            "client": ("127.0.0.1", 12345),
            "server": ("testserver", 80),
        }
    )


def test_verify_mediahelp_notify_honors_forward_bridge_allow_public_notify(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        webhook_security,
        "get_settings",
        lambda: SimpleNamespace(
            MEDIAHELP_TOKEN="",
            FORWARD_BRIDGE_ALLOW_PUBLIC_NOTIFY=True,
            WEBHOOK_TRUST_PROXY_HEADERS=False,
        ),
    )

    webhook_security.verify_mediahelp_notify(_request(), None)


def test_verify_mediahelp_notify_still_denies_public_when_disabled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        webhook_security,
        "get_settings",
        lambda: SimpleNamespace(
            MEDIAHELP_TOKEN="",
            FORWARD_BRIDGE_ALLOW_PUBLIC_NOTIFY=False,
            WEBHOOK_TRUST_PROXY_HEADERS=False,
        ),
    )

    with pytest.raises(HTTPException) as excinfo:
        webhook_security.verify_mediahelp_notify(_request(), None)

    assert excinfo.value.status_code == 403
