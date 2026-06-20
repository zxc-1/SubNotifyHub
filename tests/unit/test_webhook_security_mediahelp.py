from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from core import webhook_security


def test_mediahelp_notify_rejects_public_notify_false_string(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        webhook_security,
        "get_settings",
        lambda: SimpleNamespace(
            MEDIAHELP_TOKEN="",
            MEDIAHELP_ALLOW_PUBLIC_NOTIFY="false",
            WEBHOOK_TRUST_PROXY_HEADERS=False,
        ),
    )
    request = SimpleNamespace(
        headers={},
        query_params={},
        client=SimpleNamespace(host="127.0.0.1"),
    )

    with pytest.raises(HTTPException) as exc_info:
        webhook_security.verify_mediahelp_notify(request, None)

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == "MEDIAHELP_TOKEN_REQUIRED"
