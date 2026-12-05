import base64
from io import BytesIO

import httpx
import pytest
from fastapi import FastAPI
from PIL import Image
from starlette.middleware.sessions import SessionMiddleware

from admin.routes_base import get_admin_user
from domain.media_workflows.errors import MediaWorkflowError


@pytest.mark.asyncio
async def test_telegram_routes_require_admin_and_keep_qr_and_sensitive_validation_private():
    from admin.routes_media_telegram import router

    class Sessions:
        def __init__(self):
            self.calls = []
            self.qr_uri = "tg://login?token=synthetic"

        async def start_qr(self, actor, key, revision, *, replace):
            self.calls.append((actor, key, revision, replace))
            return {
                "challenge_id": "tgch_fixture",
                "revision": 1,
                "method": "qr",
                "state": "pending_scan" if self.qr_uri else "expired",
                "expires_at_ms": 1_000_000,
                "reason": None,
                "retry_at_ms": None,
                **({"qr_uri": self.qr_uri} if self.qr_uri else {}),
            }

    class Runtime:
        ready = False

        def require_ready(self):
            if not self.ready:
                raise MediaWorkflowError("MEDIA_WORKFLOWS_DISABLED", "disabled fixture")

    app = FastAPI()
    app.state.media_workflows = Runtime()
    app.add_middleware(SessionMiddleware, secret_key="test-only-key")
    app.include_router(router, prefix="/api/media")
    sessions = Sessions()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get("/api/media/search/telegram/session")).status_code == 401
        app.dependency_overrides[get_admin_user] = lambda: "alice"
        disabled = await client.get("/api/media/search/telegram/session")
        assert disabled.status_code == 503
        assert disabled.json()["error"]["code"] == "MEDIA_WORKFLOWS_DISABLED"
        app.state.media_workflows.ready = True
        app.state.media_telegram = sessions
        headers = {"Idempotency-Key": "sample-request"}
        started = await client.post("/api/media/search/telegram/qr-login", json={"expected_revision": 1}, headers=headers)
        assert started.status_code == 202
        assert started.headers["Cache-Control"] == "no-store"
        assert started.json()["data"]["qr_uri"] == "tg://login?token=synthetic"
        prefix, encoded = started.json()["data"]["qr_code"].split(",", 1)
        assert prefix == "data:image/png;base64"
        with Image.open(BytesIO(base64.b64decode(encoded, validate=True))) as image:
            assert image.format == "PNG" and image.width == image.height
            assert image.convert("L").getextrema() == (0, 255)
        assert started.json()["data"]["expires_at"] == "1970-01-01T00:16:40Z"
        assert sessions.calls == [("admin:alice", "sample-request", 1, False)]
        sessions.qr_uri = None
        expired = await client.post("/api/media/search/telegram/qr-login", json={"expected_revision": 1}, headers=headers)
        assert expired.json()["data"]["state"] == "expired"
        assert {"qr_code", "qr_uri"}.isdisjoint(expired.json()["data"])
        invalid = await client.post(
            "/api/media/search/telegram/challenges/tgch_fixture/password",
            json={"expected_revision": [], "password": ["synthetic-password"]},
            headers=headers,
        )
        assert invalid.status_code == 422
        assert "synthetic-password" not in invalid.text
        assert invalid.headers["Cache-Control"] == "no-store"
        missing_key = await client.post("/api/media/search/telegram/qr-login", json={"expected_revision": 1})
        assert missing_key.status_code == 422
