"""Guangya recycle retries must never become permanent deletion."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from domain.netdisk_connections.models import CredentialPayload
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import TemporaryResourceRecord
from services.netdisk_rapid.native.providers.guangya import GuangyaNativeSourceProvider
from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore
from tests.unit.netdisk_rapid.test_managed_native_share_provider import _ManagedClient, _task

pytestmark = pytest.mark.asyncio
CREDS = CredentialPayload({"access_token": "synthetic-access"}, principal_key="synthetic-user")


async def claimed_resource(store):
    now = datetime.now(UTC)
    record = TemporaryResourceRecord(
        resource_id="guangya-once",
        resource_type="provider_saved_share",
        provider="guangya",
        mount_path=None,
        file_id="saved-file",
        source_identity="guangya:share:source",
        expires_at=now,
        account_id="account",
        credential_revision=1,
        cleanup_status="pending",
    )
    await store.upsert_temp_resource(record)
    return await store.claim_temp_resource_cleanup(record.resource_id, now, now + timedelta(minutes=1))


async def test_timeout_after_recycle_is_not_resent_after_store_restart(tmp_path):
    store = PersistentNetdiskRapidStore(tmp_path / "rapid.db")
    claimed = await claimed_resource(store)
    calls = []

    class Client:
        async def delete_temp_resource(self, *, file_id, **kwargs):
            calls.append(file_id)
            raise TimeoutError("response lost after recycle")

    provider = GuangyaNativeSourceProvider(client=Client(), store=store)
    with pytest.raises(TimeoutError):
        await provider.delete_temp_resource(claimed, CREDS)
    store = PersistentNetdiskRapidStore(tmp_path / "rapid.db")
    restored = await store.get_temp_resource(claimed.resource_id)
    provider = GuangyaNativeSourceProvider(client=Client(), store=store)
    with pytest.raises(NetdiskRapidError, match="NATIVE_TEMP_RESOURCE_RECOVERY_REQUIRED"):
        await provider.delete_temp_resource(restored, CREDS)
    assert calls == ["saved-file"]


async def test_success_receipt_prevents_duplicate_delete_even_before_done_marker(tmp_path):
    store = PersistentNetdiskRapidStore(tmp_path / "rapid.db")
    claimed = await claimed_resource(store)
    calls = []

    class Client:
        async def delete_temp_resource(self, *, file_id, **kwargs):
            calls.append(file_id)

    provider = GuangyaNativeSourceProvider(client=Client(), store=store)
    await provider.delete_temp_resource(claimed, CREDS)
    reopened = PersistentNetdiskRapidStore(tmp_path / "rapid.db")
    restored = await reopened.get_temp_resource(claimed.resource_id)
    await GuangyaNativeSourceProvider(client=Client(), store=reopened).delete_temp_resource(restored, CREDS)
    assert calls == ["saved-file"]


async def test_simultaneous_cleanup_cannot_send_two_deletes(tmp_path):
    store = PersistentNetdiskRapidStore(tmp_path / "rapid.db")
    claimed = await claimed_resource(store)
    calls = []

    class Client:
        async def delete_temp_resource(self, *, file_id, **kwargs):
            calls.append(file_id)
            await asyncio.sleep(0.02)

    provider = GuangyaNativeSourceProvider(client=Client(), store=store)
    await asyncio.gather(*(provider.delete_temp_resource(claimed, CREDS) for _ in range(2)), return_exceptions=True)
    assert calls == ["saved-file"]


async def test_checkpoint_failure_stops_before_remote_write(tmp_path):
    class BrokenStore(PersistentNetdiskRapidStore):
        async def checkpoint_temp_resource_cleanup(self, *args, **kwargs):
            raise OSError("disk unavailable")

    store = BrokenStore(tmp_path / "rapid.db")
    claimed = await claimed_resource(store)
    calls = []

    class Client:
        async def delete_temp_resource(self, *, file_id, **kwargs):
            calls.append(file_id)

    with pytest.raises(OSError):
        await GuangyaNativeSourceProvider(client=Client(), store=store).delete_temp_resource(claimed, CREDS)
    assert calls == []


async def test_lost_creation_commit_retains_orphan_without_delete(tmp_path):
    class BrokenCommitStore(PersistentNetdiskRapidStore):
        async def commit_temp_resource_creation(self, *args, **kwargs):
            raise OSError("commit response unavailable")

    store = BrokenCommitStore(tmp_path / "rapid.db")
    client = _ManagedClient()
    provider = GuangyaNativeSourceProvider(client=client, store=store)
    with pytest.raises(OSError):
        await provider.resolve(replace(_task(), provider="guangya_share", source_identity="guangya:share:source"), CREDS, None)
    assert client.stage_calls == 1 and client.deleted == []
    records = await store._list_kind("temp_resource")
    evidence = [payload for key, payload in records if ":orphan:" in key]
    assert len(evidence) == 1 and evidence[0]["cleanup_status"] == "skipped" and evidence[0]["file_id"] == "saved-1"
