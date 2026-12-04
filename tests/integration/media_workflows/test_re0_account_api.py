from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi import FastAPI, HTTPException

from admin.routes_base import get_admin_user
from admin.routes_media_re0 import router
from integrations.hdhive.openapi import HDHiveOpenAPI
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.config import Re0Config
from services.media_workflows.db import Db
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.search.re0_account import Re0AccountService
from services.media_workflows.stores.events import wall_time_ms
from services.media_workflows.stores.secrets import SecretsStore


@pytest.mark.asyncio
async def test_re0_routes_with_controlled_public_client_contract(tmp_path):
    root = tmp_path / "auth.db"
    await apply_migrations(root)
    db = await Db.open(root)
    vault = MediaSecretVault.initialize(root)
    ref = await SecretsStore(db, vault).put(
        {"app_secret": "fixture-application-key"},
        purpose="search_credential",
        owner_ref="search:re0",
        created_at_ms=wall_time_ms(),
    )

    async def config():
        return Re0Config(
            base_url="https://hdhive.com",
            client_id="fixture-client",
            credential_ref=ref,
            redirect_uri="https://app.invalid/oauth",
        )

    exchanges = []

    async def transport(method, url, *, headers, json):
        assert headers["X-API-Key"] == "fixture-application-key"
        parsed = urlsplit(url)
        assert parsed.netloc == "hdhive.com"
        if parsed.path == "/api/public/openapi/oauth/token":
            assert method == "POST"
            assert json == {"grant_type": "authorization_code", "code": "synthetic-code", "redirect_uri": "https://app.invalid/oauth"}
            exchanges.append(method)
            return httpx.Response(
                200,
                json={
                    "success": True,
                    "data": {
                        "access_token": "fixture-bearer",
                        "refresh_token": "fixture-refresh",
                        "expires_in": 3600,
                        "token_type": "Bearer",
                        "scope": "query unlock",
                    },
                },
            )
        assert parsed.path == "/api/open/me" and headers["Authorization"] == "Bearer fixture-bearer"
        return httpx.Response(200, json={"success": True, "data": {"id": 142, "nickname": "private-user"}})

    service = Re0AccountService(db, vault, config, HDHiveOpenAPI(verified_base_urls=("https://hdhive.com",), request=transport))
    app = FastAPI()
    app.include_router(router)
    app.state.media_workflows = SimpleNamespace(require_ready=lambda: None, re0_account=service)
    users = [None]

    def authenticate():
        if users[0] is None:
            raise HTTPException(401)
        return users[0]

    app.dependency_overrides[get_admin_user] = authenticate
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            prefix = "/api/media/search/re0"
            assert (await client.get(prefix + "/account")).status_code == 401
            users[0] = "one"
            start = await client.post(prefix + "/authorize", json={"expected_revision": 1}, headers={"Idempotency-Key": "a"})
            assert start.status_code == 202 and start.headers["cache-control"] == "no-store"
            details = start.json()["data"]
            state = parse_qs(urlsplit(details["authorization_url"]).query)["state"][0]
            body = {"expected_revision": 1, "challenge_id": details["challenge_id"], "code": "synthetic-code", "state": state}
            users[0] = "two"
            reply = await client.post(prefix + "/confirm", json=body, headers={"Idempotency-Key": "c"})
            assert reply.status_code == 404 and exchanges == []
            users[0] = "one"
            reply = await client.post(prefix + "/confirm", json=body, headers={"Idempotency-Key": "c"})
            assert reply.status_code == 200 and reply.json()["data"]["state"] == "ready"
            assert all(secret not in reply.text for secret in ("synthetic-code", "fixture-bearer", "private-user", state))
            assert len(exchanges) == 1
            assert "fixture-bearer" not in str([tuple(row) for row in await db.fetchall("SELECT response_json FROM mw_idempotency")])
    finally:
        await db.close()
