from __future__ import annotations

from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import mediahelp
from bootstrap.http_errors import register_exception_handlers
from core import webhook_security


def test_notify_mediahelp_rejects_unauthorized_invalid_json_before_body_validation(monkeypatch) -> None:
    monkeypatch.setattr(
        webhook_security,
        "get_settings",
        lambda: SimpleNamespace(
            MEDIAHELP_TOKEN="expected-token",
            FORWARD_BRIDGE_ALLOW_PUBLIC_NOTIFY=False,
            MEDIAHELP_ALLOW_PUBLIC_NOTIFY=False,
            WEBHOOK_TRUST_PROXY_HEADERS=False,
            DEBUG_ENABLE_DEBUG_API=False,
        ),
    )

    app = FastAPI()
    register_exception_handlers(app=app, settings=SimpleNamespace(DEBUG_ENABLE_DEBUG_API=False))
    app.include_router(mediahelp.router)

    with TestClient(app) as client:
        response = client.post(
            "/notify/mediahelp",
            content="{not-valid-json",
            headers={"content-type": "application/json"},
        )

    assert response.status_code == 401
    body = response.json()
    assert body["error"]["message"] == "invalid or missing mediahelp token"
    assert "detail" not in body
