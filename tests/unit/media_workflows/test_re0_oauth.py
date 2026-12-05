import asyncio
from urllib.parse import parse_qs, urlsplit

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.config import Re0Config
from services.media_workflows.db import Db
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.secrets import SecretsStore


@pytest.mark.asyncio
async def test_re0_authorization_is_actor_bound_single_use_and_refresh_is_single_flight(tmp_path):
    from integrations.hdhive.openapi import OAuthIdentity, OAuthToken
    from services.media_workflows.search.re0_account import Re0AccountService

    now = [1_000_000]

    class Api:
        exchanges = 0
        refreshes = 0

        def verified(self, base_url):
            return True

        def authorization_url(self, app, state):
            return f"https://hdhive.com/openapi/authorize?state={state}"

        async def exchange(self, app, code):
            self.exchanges += 1
            assert code == "test-code"
            return OAuthToken("test-access", "test-refresh", 60, ("profile",))

        async def identity(self, app, access_token):
            return OAuthIdentity("42", "Alice")

        async def refresh(self, app, refresh_token):
            assert refresh_token == "test-refresh"
            self.refreshes += 1
            await asyncio.sleep(0)
            return OAuthToken("new-access", "new-refresh", 3600, ("profile",))

    path = tmp_path / "re0.db"
    await apply_migrations(path)
    db = await Db.open(path)
    vault = MediaSecretVault.initialize(path)
    ref = await SecretsStore(db, vault).put(
        {"app_secret": "test-app-secret"},
        purpose="search_credential",
        owner_ref="search:re0",
        created_at_ms=now[0],
    )

    async def config():
        return Re0Config(base_url="https://hdhive.com", client_id="test-client", redirect_uri="https://app.invalid/callback", credential_ref=ref)

    try:
        api = Api()
        service = Re0AccountService(db, vault, config, api, clock=lambda: now[0])
        assert (await service.status())["state"] == "disconnected"
        start = await service.authorize("admin:a", "first", 1)
        state = parse_qs(urlsplit(start["authorization_url"]).query)["state"][0]
        assert await service.authorize("admin:a", "first", 1) == start
        with pytest.raises(MediaWorkflowError) as exc:
            await service.confirm("admin:b", "second", start["challenge_id"], 1, "test-code", state)
        assert exc.value.code == "NOT_FOUND"
        ready = await service.confirm("admin:a", "second", start["challenge_id"], 1, "test-code", state)
        assert ready["state"] == "ready"
        assert ready["masked_identity"] != "Alice" and api.exchanges == 1
        assert await service.confirm("admin:a", "second", start["challenge_id"], 1, "test-code", state) == ready
        now[0] += 55_000
        identities = await asyncio.gather(*(service.credentials(generation=ready["account_generation"]) for _ in range(4)))
        assert len({item.account_key for item in identities}) == 1 and api.refreshes == 1
        assert {item.access_token for item in identities} == {"new-access"}
        receipts = str([tuple(row) for row in await db.fetchall("SELECT response_json FROM mw_idempotency")])
        assert state not in receipts and "test-code" not in receipts and "test-access" not in receipts
        stopped = await service.disconnect("admin:a", "disconnect", ready["account_revision"])
        assert stopped["remote_revocation"] == "not_requested"
        with pytest.raises(MediaWorkflowError) as exc:
            await service.credentials(generation=ready["account_generation"])
        assert exc.value.code == "SESSION_IDENTITY_CHANGED"
    finally:
        await db.close()
