from dataclasses import replace

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.models import CommandContext, JobCommand, MediaEvidence, ResourceHit, ResourceProvenance
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.config import UnlockBudget
from services.media_workflows.db import Db
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.receipts import ReceiptStore
from services.media_workflows.stores.secrets import SecretsStore

pytestmark = pytest.mark.asyncio


async def test_unknown_unlock_keeps_budget_and_reconciles_without_second_charge(tmp_path):
    from services.media_workflows.search.resource_access import ResourceAccessService

    path = tmp_path / "media.db"
    await apply_migrations(path)
    vault = MediaSecretVault.initialize(path)
    db = await Db.open(path)

    def clock():
        return 1000

    jobs = JobStore(db, clock=clock)
    secrets = SecretsStore(db, vault)
    source = ResourceProvenance("re0", None, None, None, None, None)
    hit = ResourceHit(
        "h",
        "share",
        "locked",
        "pan115",
        {"resource_id": "slug", "estimated_unlock_cost": 3},
        None,
        MediaEvidence("Movie", 2025, (), {}, 1, ()),
        1,
        "movie",
        (source,),
    )
    budget = UnlockBudget(enabled=True, max_points_per_run=3, max_unlocks_per_run=1)
    credentials = {"url": "https://115.com/s/fixture", "password": "test-secret"}

    class Adapter:
        calls = 0
        ready = False
        account = "source-account"

        async def account_key(self):
            return self.account

        async def lookup(self, h):
            if self.ready:
                ref = await secrets.put(credentials, purpose="share_access", owner_ref="library:default", created_at_ms=1000)
                return replace(h, access_state="ready", secret_ref=ref)

        async def resolve(self, h, key, max_points):
            self.calls += 1
            assert max_points == 3
            raise TimeoutError("response lost")

    async def claim(key):
        await jobs.create(JobCommand("subscription.run", key, key, {}, 1, "library:default", CommandContext("admin", "admin_api", key, key, "native:fixture")))
        return await jobs.claim(key, 1000, 60000)

    adapter = Adapter()
    kw = dict(adapter=adapter, budget=budget, owner_ref="library:default", enable_rapid=False, allowed_providers=("pan115",))
    try:
        service = ResourceAccessService(jobs, ReceiptStore(db, jobs), secrets)
        a = await claim("one")
        assert await service.resolve(a, hit, **kw, preview=True) == hit
        with pytest.raises(MediaWorkflowError) as error:
            await service.resolve(a, hit, **kw)
        assert error.value.code == "UNLOCK_OUTCOME_UNKNOWN"
        b = await claim("two")
        with pytest.raises(MediaWorkflowError) as error:
            await service.resolve(b, replace(hit, source_ref={**hit.source_ref, "resource_id": "slug-b"}), **kw)
        assert error.value.code == "UNLOCK_BUDGET_EXCEEDED"
        await db.close()
        db = await Db.open(path)
        jobs = JobStore(db, clock=clock)
        secrets = SecretsStore(db, MediaSecretVault.open(path))
        service = ResourceAccessService(jobs, ReceiptStore(db, jobs), secrets)
        adapter.ready = True
        result = await service.resolve(a, hit, **kw)
        assert result.access_state == "ready"
        assert await secrets.get(result.secret_ref, purpose="share_access", owner_ref="library:default", now_ms=1000) == credentials
        reused = await service.resolve(b, hit, **kw)
        assert await secrets.get(reused.secret_ref, purpose="share_access", owner_ref="library:default", now_ms=1000) == credentials
        row = await db.fetchone("SELECT state,intent_json,receipt_json FROM mw_operation_receipts WHERE kind='resource.unlock'")
        assert row["state"] == "confirmed" and "test-secret" not in str(tuple(row))
        assert adapter.calls == 1
    finally:
        await db.close()
