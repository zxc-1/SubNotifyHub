import asyncio
import json

import pytest

from domain.media_workflows.errors import MediaWorkflowError
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.db import Db
from services.media_workflows.migrations import apply_migrations

pytestmark = pytest.mark.asyncio


async def test_canonical_hmac_replays_across_connections_and_binds_actor(tmp_path):
    from services.media_workflows.stores.idempotency import IdempotencyStore

    path = tmp_path / "media.db"
    await apply_migrations(path)
    vault = MediaSecretVault.initialize(path)
    first, second = await Db.open(path), await Db.open(path)
    calls = 0

    async def command(tx):
        nonlocal calls
        calls += 1
        await tx.execute("UPDATE mw_runtime_control SET revision=revision+1")
        return 201, {"revision": calls + 1}

    try:
        a, b = IdempotencyStore(first, vault), IdempotencyStore(second, vault)
        args = ("admin:a", "profile.create", "key")
        results = await asyncio.gather(
            a.execute(*args, {"name": "one", "password": "secret-test-123"}, command),
            b.execute(*args, {"password": "secret-test-123", "name": "one"}, command),
        )
        assert results == [(201, {"revision": 2})] * 2
        assert calls == 1
        rows = await first.fetchall("SELECT * FROM mw_idempotency")
        assert "secret-test-123" not in json.dumps([dict(r) for r in rows])
        with pytest.raises(MediaWorkflowError) as exc:
            await b.execute(*args, {"name": "one", "password": "different"}, command)
        assert exc.value.code == "IDEMPOTENCY_CONFLICT"
        assert await b.execute("admin:b", "profile.create", "key", {}, command) == (201, {"revision": 3})
    finally:
        await first.close()
        await second.close()


async def test_failed_transaction_can_retry_but_reserved_request_never_replays_side_effect(tmp_path):
    from services.media_workflows.stores.idempotency import IdempotencyStore

    path = tmp_path / "media.db"
    await apply_migrations(path)
    db = await Db.open(path)
    store = IdempotencyStore(db, MediaSecretVault.initialize(path))
    args = ("a", "op", "key", {})
    try:

        async def failure(tx):
            await tx.execute("UPDATE mw_runtime_control SET revision=9")
            raise RuntimeError("event write failed")

        with pytest.raises(RuntimeError):
            await store.execute(*args, failure)
        assert not await db.fetchall("SELECT * FROM mw_idempotency")
        assert (await db.fetchone("SELECT revision FROM mw_runtime_control"))[0] == 1

        async def ok(tx):
            return 202, {"accepted": True}

        await store.execute(*args, ok)
        await db.execute("UPDATE mw_idempotency SET state='reserved',expires_at_ms=0,response_json=NULL")
        with pytest.raises(MediaWorkflowError) as err:
            await store.execute(*args, failure)
        assert err.value.code == "IDEMPOTENCY_IN_PROGRESS"
    finally:
        await db.close()
