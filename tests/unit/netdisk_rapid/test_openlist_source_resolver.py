from __future__ import annotations

import importlib
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import (
    DetectedShare,
    HashBundle,
    MaterialMode,
    SourceCapability,
    SourceDisposition,
    SourceObject,
    SourceStage,
    TaskStatus,
    TemporaryResourceRecord,
    TransferMode,
    TransferTaskRecord,
)
from services.netdisk_rapid.openlist_fallback import OpenListFallbackResult
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


def resolver_module():
    try:
        return importlib.import_module("services.netdisk_rapid.openlist_source_resolver")
    except ModuleNotFoundError:
        pytest.fail("OpenList source resolver module is not implemented")


def source(path: str, *, provider: str = "openlist") -> SourceObject:
    return SourceObject(
        provider=provider,
        identity=f"openlist:{path}",
        path=path,
        name=path.rsplit("/", 1)[-1],
        size=100,
        is_dir=False,
        hashes=HashBundle(sha1="A" * 40, provenance="openlist"),
        capability=SourceCapability(can_read_range=True),
    )


def record(
    *,
    source_type: str,
    source_path: str,
    provider: str = "openlist",
    owned_resource_id: str | None = None,
    source_resource_id: str | None = None,
    source_resource_version: int | None = None,
    source_disposition: SourceDisposition | None = None,
    resolved_path: str | None = None,
) -> TransferTaskRecord:
    now = datetime.now(UTC)
    return TransferTaskRecord(
        task_id="task-1",
        source_type=source_type,
        provider=provider,
        source_identity="source-1",
        source_path=source_path,
        target_type="115_normal",
        target_cid="0",
        transfer_mode=TransferMode.REJECT,
        material_mode=MaterialMode.REJECT,
        source_stage=SourceStage.NONE,
        status=TaskStatus.PENDING,
        created_at=now,
        updated_at=now,
        source_share_id="share-1" if source_type == "openlist_share" else None,
        owned_temp_resource_id=owned_resource_id,
        source_temp_resource_id=source_resource_id,
        source_temp_resource_version=source_resource_version,
        source_disposition=source_disposition,
        openlist_transfer_source_path=resolved_path,
    )


class FakeDetector:
    def __init__(self) -> None:
        self.calls = []

    def detect(self, share) -> DetectedShare:
        self.calls.append(share)
        if "quark" in share.raw_url:
            provider = "quark_share"
        elif "guangya" in share.raw_url:
            provider = "guangya_share"
        else:
            provider = "aliyun_share"
        return DetectedShare(provider, "share-1", share.password, share.raw_url, "high")


class FakeAdapter:
    def __init__(self) -> None:
        self.object_calls = []
        self.reader_calls = []

    async def object_for_input(self, openlist_input):
        self.object_calls.append(openlist_input)
        return source(openlist_input.path)

    async def range_reader_for(self, source_value):
        self.reader_calls.append(source_value.path)
        return object()


class FakeFallback:
    def __init__(self, store) -> None:
        self.store = store
        self.dynamic_calls = []
        self.source_calls = []
        self.release_calls = []
        self.release_error: Exception | None = None

    async def resolve_source(self, source_value):
        self.source_calls.append(source_value.path)
        return OpenListFallbackResult(source_value, object())

    async def resolve_dynamic_share(self, detected, *, owner_id):
        self.dynamic_calls.append((detected.provider, owner_id))
        owned = detected.provider == "quark_share"
        resource_id = f"resource:{detected.provider}"
        mount_path = "/quark-tmp" if owned else "/share-mount"
        expires_at = datetime.now(UTC) + timedelta(hours=1)
        resource = await self.store.upsert_temp_resource(
            TemporaryResourceRecord(
                resource_id=resource_id,
                resource_type="provider_saved_share" if owned else "openlist_storage",
                provider=detected.provider,
                mount_path=mount_path,
                file_id="folder-1" if owned else "storage-1",
                source_identity=f"{detected.provider}:share-1",
                expires_at=expires_at,
                cleanup_status="pending",
            )
        )
        await self.store.acquire_temp_resource(resource_id, owner_id, expires_at, resource.lifecycle_version)

        async def release() -> None:
            self.release_calls.append((resource_id, owner_id))
            if self.release_error is not None:
                raise self.release_error

        return OpenListFallbackResult(
            source(f"{mount_path}/Movie.mkv", provider=detected.provider),
            object(),
            release=release,
            resource_id=resource_id,
            lifecycle_version=resource.lifecycle_version,
        )


class SourcePreflight:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def require_source_ready(self, provider: str, path: str):
        self.calls.append((provider, path))


def build(store):
    adapter = FakeAdapter()
    fallback = FakeFallback(store)
    preflight = SourcePreflight()
    subject = resolver_module().OpenListSourceResolver(
        store=store,
        detector=FakeDetector(),
        openlist_adapter=adapter,
        fallback_resolver=fallback,
        capability_gateway=preflight,
    )
    return subject, adapter, fallback, preflight


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://pan.quark.cn/s/share-1", SourceDisposition.OWNED_TEMPORARY),
        ("https://www.aliyundrive.com/s/share-1", SourceDisposition.TEMPORARY_READONLY_MOUNT),
    ],
)
async def test_share_sources_are_classified_from_the_managed_resource(url, expected) -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    rec = record(source_type="share_url", source_path=url, provider="unknown")
    await store.create_task(rec)
    subject, _adapter, _fallback, preflight = build(store)

    resolved = await subject.resolve(rec)

    assert resolved.disposition is expected
    assert resolved.resource_id is not None
    saved = await store.get_task(rec.task_id)
    assert saved.source_disposition is expected
    assert saved.source_temp_resource_id == resolved.resource_id
    assert saved.openlist_transfer_source_path == resolved.source.path
    assert preflight.calls == [(saved.provider, resolved.source.path)]


async def test_raw_dynamic_share_releases_owner_when_source_preflight_fails() -> None:
    class FailingPreflight(SourcePreflight):
        async def require_source_ready(self, provider: str, path: str):
            await super().require_source_ready(provider, path)
            raise NetdiskRapidError("OPENLIST_SOURCE_NOT_READY", "source preflight failed")

    store = AsyncInMemoryNetdiskRapidStore()
    rec = record(source_type="share_url", source_path="https://www.aliyundrive.com/s/share-1", provider="unknown")
    await store.create_task(rec)
    subject, _adapter, fallback, _preflight = build(store)
    subject._capability_gateway = FailingPreflight()

    with pytest.raises(NetdiskRapidError) as exc:
        await subject.resolve(rec)

    resource_id = "resource:aliyun_share"
    assert exc.value.code == "OPENLIST_SOURCE_NOT_READY"
    assert fallback.release_calls == [(resource_id, rec.task_id)]
    assert await store.has_active_temp_resource_owner(resource_id, rec.task_id, datetime.now(UTC)) is False
    assert (await store.get_task(rec.task_id)).source_temp_resource_id is None


async def test_raw_dynamic_share_releases_owner_when_task_persist_fails() -> None:
    class PersistFailingStore(AsyncInMemoryNetdiskRapidStore):
        async def update_task(self, task_id, patch):
            raise RuntimeError("task persist failed")

    store = PersistFailingStore()
    rec = record(source_type="share_url", source_path="https://www.aliyundrive.com/s/share-1", provider="unknown")
    await store.create_task(rec)
    subject, _adapter, fallback, _preflight = build(store)

    with pytest.raises(RuntimeError, match="task persist failed"):
        await subject.resolve(rec)

    resource_id = "resource:aliyun_share"
    assert fallback.release_calls == [(resource_id, rec.task_id)]
    assert await store.has_active_temp_resource_owner(resource_id, rec.task_id, datetime.now(UTC)) is False
    assert (await store.get_task(rec.task_id)).source_temp_resource_id is None


async def test_raw_dynamic_share_cleanup_error_does_not_mask_preflight_failure() -> None:
    class FailingPreflight(SourcePreflight):
        async def require_source_ready(self, provider: str, path: str):
            raise NetdiskRapidError("OPENLIST_SOURCE_NOT_READY", "source preflight failed")

    store = AsyncInMemoryNetdiskRapidStore()
    rec = record(source_type="share_url", source_path="https://www.aliyundrive.com/s/share-1", provider="unknown")
    await store.create_task(rec)
    subject, _adapter, fallback, _preflight = build(store)
    subject._capability_gateway = FailingPreflight()
    fallback.release_error = RuntimeError("fallback cleanup failed")

    with pytest.raises(NetdiskRapidError) as exc:
        await subject.resolve(rec)

    resource_id = "resource:aliyun_share"
    assert exc.value.code == "OPENLIST_SOURCE_NOT_READY"
    assert await store.has_active_temp_resource_owner(resource_id, rec.task_id, datetime.now(UTC)) is False
    assert any("RuntimeError" in note for note in getattr(exc.value, "__notes__", ()))


async def test_plain_openlist_path_is_persistent_and_never_claimed_as_owned() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    rec = record(source_type="openlist_path", source_path="/media/Movie.mkv")
    await store.create_task(rec)
    subject, _adapter, _fallback, preflight = build(store)

    resolved = await subject.resolve(rec)

    assert resolved.disposition is SourceDisposition.PERSISTENT_PATH
    assert resolved.resource_id is None
    assert preflight.calls == []


async def test_provider_for_raw_share_url_uses_sync_detector_without_creating_storage() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    subject, _adapter, fallback, preflight = build(store)
    rec = record(
        source_type="share_url",
        source_path="https://www.guangyapan.com/s/raw-share-id",
        provider="unknown",
    )

    provider = subject.provider_for(rec)

    assert provider == "guangya_share"
    assert fallback.dynamic_calls == []
    assert preflight.calls == []


async def test_managed_source_uses_resource_provider_for_file_preflight() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    expires_at = datetime.now(UTC) + timedelta(hours=1)
    resource_id = "resource:thunder"
    resource = await store.upsert_temp_resource(
        TemporaryResourceRecord(
            resource_id,
            "openlist_storage",
            "thunder_share",
            "/mount",
            "storage-1",
            "source-1",
            expires_at,
            "pending",
        )
    )
    await store.acquire_temp_resource(resource_id, "task-1", expires_at, resource.lifecycle_version)
    rec = record(
        source_type="openlist_path",
        source_path="/mount/Movie.cas",
        provider="openlist",
        source_resource_id=resource_id,
        source_resource_version=resource.lifecycle_version,
    )
    await store.create_task(rec)
    subject, _adapter, _fallback, preflight = build(store)

    resolved = await subject.resolve(rec)

    assert resolved.source.path == "/mount/Movie.cas"
    assert preflight.calls == [("thunder_share", "/mount/Movie.cas")]
    assert (await store.get_task(rec.task_id)).provider == "thunder_share"


async def test_managed_source_rejects_stale_task_version_after_same_id_rebuild() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    now = datetime.now(UTC)
    lifecycle_a = await store.upsert_temp_resource(
        TemporaryResourceRecord(
            "resource:aba",
            "openlist_storage",
            "thunder_share",
            "/mount",
            "storage-a",
            "source-1",
            now - timedelta(seconds=1),
            "pending",
        )
    )
    claimed = await store.claim_temp_resource_cleanup(lifecycle_a.resource_id, now, now + timedelta(minutes=1))
    await store.mark_temp_cleanup_done(lifecycle_a.resource_id, claimed.cleanup_claim_token)
    lifecycle_b = await store.upsert_temp_resource(
        replace(
            lifecycle_a,
            file_id="storage-b",
            expires_at=now + timedelta(hours=1),
            cleanup_status="pending",
            cleanup_claim_expires_at=None,
            cleanup_claim_token=None,
        )
    )
    await store.acquire_temp_resource(
        lifecycle_b.resource_id,
        "task-1",
        lifecycle_b.expires_at,
        lifecycle_b.lifecycle_version,
    )
    stale = record(
        source_type="openlist_path",
        source_path="/mount/Movie.cas",
        provider="openlist",
        source_resource_id=lifecycle_a.resource_id,
        source_resource_version=lifecycle_a.lifecycle_version,
    )
    await store.create_task(stale)
    subject, _adapter, _fallback, _preflight = build(store)

    with pytest.raises(NetdiskRapidError) as exc_info:
        await subject.resolve(stale)

    assert exc_info.value.code == "OPENLIST_TRANSFER_SOURCE_NOT_OWNED"


async def test_managed_fallback_rejects_stale_version_after_same_id_rebuild() -> None:
    from types import SimpleNamespace

    store = AsyncInMemoryNetdiskRapidStore()
    now = datetime.now(UTC)
    lifecycle_a = await store.upsert_temp_resource(
        TemporaryResourceRecord(
            "resource:fallback-aba",
            "openlist_storage",
            "aliyun_share",
            "/mount",
            "storage-a",
            "source-1",
            now - timedelta(seconds=1),
            "pending",
        )
    )
    claimed = await store.claim_temp_resource_cleanup(lifecycle_a.resource_id, now, now + timedelta(minutes=1))
    await store.mark_temp_cleanup_done(lifecycle_a.resource_id, claimed.cleanup_claim_token)
    lifecycle_b = await store.upsert_temp_resource(
        replace(
            lifecycle_a,
            file_id="storage-b",
            expires_at=now + timedelta(hours=1),
            cleanup_status="pending",
            cleanup_claim_expires_at=None,
            cleanup_claim_token=None,
        )
    )
    await store.acquire_temp_resource(lifecycle_b.resource_id, "task-1", lifecycle_b.expires_at, lifecycle_b.lifecycle_version)
    stale_fallback = SimpleNamespace(
        source=source("/mount/Movie.mkv", provider="aliyun_share"),
        range_reader=object(),
        resource_id=lifecycle_a.resource_id,
        lifecycle_version=lifecycle_a.lifecycle_version,
        release=None,
    )
    subject, _adapter, _fallback, _preflight = build(store)

    with pytest.raises(NetdiskRapidError) as exc_info:
        await subject._from_managed_fallback(
            record(source_type="share_url", source_path="https://example.invalid/share", provider="unknown"),
            stale_fallback,
        )

    assert exc_info.value.code == "OPENLIST_TRANSFER_SOURCE_NOT_OWNED"


async def test_legacy_task_none_version_matches_only_legacy_resource_and_owner_v0() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    now = datetime.now(UTC)
    legacy = TemporaryResourceRecord(
        "resource:legacy-v0",
        "openlist_storage",
        "thunder_share",
        "/mount",
        "storage-legacy",
        "source-1",
        now + timedelta(hours=1),
        "pending",
        lifecycle_version=0,
    )
    store._temp_resources[legacy.resource_id] = legacy
    await store.acquire_temp_resource(legacy.resource_id, "task-1", legacy.expires_at, 0)
    legacy_task = record(
        source_type="openlist_path",
        source_path="/mount/Movie.cas",
        provider="openlist",
        source_resource_id=legacy.resource_id,
        source_resource_version=None,
    )
    await store.create_task(legacy_task)
    subject, _adapter, _fallback, _preflight = build(store)

    resolved = await subject.resolve(legacy_task)

    assert resolved.lifecycle_version == 0


async def test_owned_openlist_path_requires_current_task_owner_lease() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    expires_at = datetime.now(UTC) + timedelta(hours=1)
    await store.upsert_temp_resource(
        TemporaryResourceRecord(
            "resource:quark",
            "provider_saved_share",
            "quark_share",
            "/quark-tmp",
            "folder-1",
            "source-1",
            expires_at,
            "pending",
        )
    )
    rec = record(
        source_type="openlist_path",
        source_path="/quark-tmp/Movie.mkv",
        owned_resource_id="resource:quark",
    )
    await store.create_task(rec)
    subject, _adapter, _fallback, _preflight = build(store)

    with pytest.raises(NetdiskRapidError) as exc:
        await subject.resolve(rec)

    assert exc.value.code == "OPENLIST_TRANSFER_SOURCE_NOT_OWNED"


async def test_persisted_owned_disposition_without_resource_record_is_rejected() -> None:
    store = AsyncInMemoryNetdiskRapidStore()
    rec = record(
        source_type="openlist_path",
        source_path="/quark-tmp/Movie.mkv",
        source_disposition=SourceDisposition.OWNED_TEMPORARY,
        resolved_path="/quark-tmp/Movie.mkv",
    )
    await store.create_task(rec)
    subject, _adapter, _fallback, _preflight = build(store)

    with pytest.raises(NetdiskRapidError) as exc:
        await subject.resolve(rec)

    assert exc.value.code == "OPENLIST_TRANSFER_SOURCE_NOT_OWNED"
