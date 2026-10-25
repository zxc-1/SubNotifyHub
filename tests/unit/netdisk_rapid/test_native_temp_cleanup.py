from __future__ import annotations

import secrets
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from domain.netdisk_connections.models import CredentialPayload
from services.netdisk_rapid.models import (
    MaterialMode,
    SourceStage,
    TaskStatus,
    TemporaryResourceRecord,
    TransferMode,
    TransferTaskRecord,
)
from services.netdisk_rapid.native.registry import NativeProviderRegistry
from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


class _CredentialResolver:
    def __init__(self) -> None:
        self.leased: list[str] = []
        self.cookie = secrets.token_urlsafe(18)

    @asynccontextmanager
    async def lease(self, account_id: str):
        self.leased.append(account_id)
        yield CredentialPayload(values={"cookie": self.cookie})


class _CleanupProvider:
    provider_id = "quark"

    def __init__(self, *, error: BaseException | None = None) -> None:
        self.error = error
        self.deleted: list[tuple[TemporaryResourceRecord, CredentialPayload]] = []

    async def delete_temp_resource(self, resource: TemporaryResourceRecord, credential: CredentialPayload) -> None:
        self.deleted.append((resource, credential))
        if self.error is not None:
            raise self.error


def _resource(now: datetime) -> TemporaryResourceRecord:
    return TemporaryResourceRecord(
        resource_id="native-quark-saved:resource-1",
        resource_type="provider_saved_share",
        provider="quark",
        mount_path=None,
        file_id="remote-folder-1",
        source_identity="quark:share:file-1:4",
        expires_at=now - timedelta(seconds=1),
        cleanup_status="pending",
        account_id="quark-account-2",
        credential_revision=7,
    )


def _active_task(resource: TemporaryResourceRecord, now: datetime) -> TransferTaskRecord:
    return TransferTaskRecord(
        task_id="task-native-active",
        source_type="provider_share_entry",
        provider="quark",
        source_identity="quark:share:file-1",
        source_path="/movie.mkv",
        target_type="115_normal",
        target_cid="0",
        transfer_mode=TransferMode.TARGET_NATIVE_UPLOAD,
        material_mode=MaterialMode.STRICT_RAPID,
        source_stage=SourceStage.NATIVE,
        status=TaskStatus.UPLOADING,
        created_at=now,
        updated_at=now,
        source_temp_resource_id=resource.resource_id,
        source_temp_resource_version=resource.lifecycle_version,
    )


async def test_native_cleanup_claims_due_resource_and_leases_persisted_account() -> None:
    from services.netdisk_rapid.native.temp_cleanup import NativeTempResourceCleanupService

    now = datetime.now(UTC)
    store = AsyncInMemoryNetdiskRapidStore()
    stored = await store.upsert_temp_resource(_resource(now))
    provider = _CleanupProvider()
    credentials = _CredentialResolver()
    cleanup = NativeTempResourceCleanupService(
        store=store,
        provider_registry=NativeProviderRegistry((provider,)),
        credential_resolver=credentials,
        batch_size=10,
    )

    assert await cleanup.run_once(now) == 1
    assert credentials.leased == ["quark-account-2"]
    assert len(provider.deleted) == 1
    claimed, credential = provider.deleted[0]
    assert claimed.resource_id == stored.resource_id
    assert claimed.cleanup_status == "cleaning"
    assert credential.values["cookie"] == credentials.cookie
    persisted = await store.get_temp_resource(stored.resource_id)
    assert persisted is not None
    assert persisted.cleanup_status == "done"

    restarted = NativeTempResourceCleanupService(
        store=store,
        provider_registry=NativeProviderRegistry((provider,)),
        credential_resolver=credentials,
        batch_size=10,
    )
    assert await restarted.run_once(now + timedelta(minutes=10)) == 0
    assert len(provider.deleted) == 1


async def test_native_cleanup_does_not_reclaim_resource_held_by_active_task() -> None:
    from services.netdisk_rapid.native.temp_cleanup import NativeTempResourceCleanupService

    now = datetime.now(UTC)
    store = AsyncInMemoryNetdiskRapidStore()
    stored = await store.upsert_temp_resource(_resource(now))
    await store.create_task(_active_task(stored, now))
    provider = _CleanupProvider()
    cleanup = NativeTempResourceCleanupService(
        store=store,
        provider_registry=NativeProviderRegistry((provider,)),
        credential_resolver=_CredentialResolver(),
        batch_size=10,
    )

    assert await cleanup.run_once(now) == 0
    assert provider.deleted == []
    persisted = await store.get_temp_resource(stored.resource_id)
    assert persisted is not None
    assert persisted.cleanup_status == "pending"


async def test_native_temp_cleanup_account_binding_survives_sqlite_reopen(tmp_path) -> None:
    now = datetime.now(UTC)
    db_path = tmp_path / "runtime.db"
    stored = await PersistentNetdiskRapidStore(db_path).upsert_temp_resource(_resource(now))

    reopened = await PersistentNetdiskRapidStore(db_path).get_temp_resource(stored.resource_id)

    assert reopened is not None
    assert reopened.account_id == "quark-account-2"
    assert reopened.credential_revision == 7


async def test_native_cleanup_failure_is_retryable_and_does_not_persist_secret() -> None:
    from services.netdisk_rapid.native.temp_cleanup import NativeTempResourceCleanupService

    now = datetime.now(UTC)
    store = AsyncInMemoryNetdiskRapidStore()
    stored = await store.upsert_temp_resource(_resource(now))
    secret = secrets.token_urlsafe(24)
    provider = _CleanupProvider(error=RuntimeError(f"delete failed: {secret}"))
    cleanup = NativeTempResourceCleanupService(
        store=store,
        provider_registry=NativeProviderRegistry((provider,)),
        credential_resolver=_CredentialResolver(),
        batch_size=10,
    )

    assert await cleanup.run_once(now) == 0
    persisted = await store.get_temp_resource(stored.resource_id)
    assert persisted is not None
    assert persisted.cleanup_status == "failed"
    assert persisted.last_error == "native temporary resource deletion failed"
    assert secret not in repr(persisted)


@pytest.mark.parametrize("account_id", (None, ""))
async def test_native_cleanup_fails_closed_without_persisted_account(account_id: str | None) -> None:
    from services.netdisk_rapid.native.temp_cleanup import NativeTempResourceCleanupService

    now = datetime.now(UTC)
    store = AsyncInMemoryNetdiskRapidStore()
    stored = await store.upsert_temp_resource(
        replace(
            _resource(now),
            resource_id=f"native-quark-saved:missing-account-{account_id!r}",
            account_id=account_id,
        )
    )
    provider = _CleanupProvider()
    credentials = _CredentialResolver()
    cleanup = NativeTempResourceCleanupService(
        store=store,
        provider_registry=NativeProviderRegistry((provider,)),
        credential_resolver=credentials,
        batch_size=10,
    )

    assert await cleanup.run_once(now) == 0
    persisted = await store.get_temp_resource(stored.resource_id)
    assert persisted is not None
    assert persisted.cleanup_status == "failed"
    assert persisted.last_error == "native temporary resource account is unavailable"
    assert credentials.leased == []
    assert provider.deleted == []
