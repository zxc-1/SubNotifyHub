from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import (
    HashBundle,
    MaterialMode,
    RapidShareEntry,
    RapidShareListing,
    SourceStage,
    TaskStatus,
    TransferMode,
    TransferTaskPatch,
    TransferTaskRecord,
)
from services.netdisk_rapid.native.content import ResolvedNativeSource, TargetWriteResult, UploadCheckpoint
from services.netdisk_rapid.native.models import SourceLocator, SourceRoot
from services.netdisk_rapid.native.registry import NativeProviderRegistry
from services.netdisk_rapid.runtime_factory import NetdiskRapidRuntimeFactory
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


class Content:
    supports_range = True
    data = b"synthetic original content"
    size = len(data)

    def __init__(self):
        self.downloads = 0

    async def read_range(self, offset, length):
        return self.data[offset : offset + length]

    async def iter_bytes(self, offset=0):
        self.downloads += 1
        yield self.data[offset:]


class Provider:
    provider_id = "pan123"

    def __init__(self, sha1=True):
        self.content = Content()
        self.has_hash = sha1

    async def list_share(self, share, *, parent_ref, access_secret):
        return RapidShareListing((RapidShareEntry("original.bin", self.content.size, False, "file-1"),), 1)

    async def resolve_root(self, share, *, access_secret):
        return SourceRoot(SourceLocator(self.provider_id, share.share_id, "file-1", "/original.bin"), False)

    async def resolve(self, task, credential, access_secret):
        return ResolvedNativeSource(
            self.provider_id,
            "pan123:original",
            "original.bin",
            self.content.size,
            HashBundle(sha1=hashlib.sha1(self.content.data).hexdigest() if self.has_hash else None),
            self.content,
        )

    async def refresh_content(self, source, credential, access_secret):
        return self.content


class Writer:
    def __init__(self, hit=True, upload_reused=False, rapid_reused=None):
        self.hit = hit
        self.upload_reused = upload_reused
        self.uploads = 0
        self.rapids = 0
        self.rapid_reused = hit if rapid_reused is None else rapid_reused

    async def rapid(self, source, cid):
        self.rapids += 1
        return TargetWriteResult(
            self.hit,
            "123" if self.hit else None,
            source.name,
            source.size,
            source.hashes.sha1,
            reused=self.rapid_reused,
            error_code=None if self.hit else "TARGET_RAPID_MISS",
        )

    async def upload(self, source, cid, checkpoint, progress, *, checkpoint_sink):
        self.uploads += 1
        with source.content.open_file() as stream:
            assert stream.read() == Content.data
        return TargetWriteResult(True, "123", source.name, source.size, source.hashes.sha1, reused=self.upload_reused)

    async def verify(self, result, source):
        return True


async def build(tmp_path, provider, writer, *, store=None):
    settings = SimpleNamespace(
        NETDISK_RAPID_ENABLED=True,
        CLOUD115_COOKIE="UID=synthetic",
        NETDISK_RAPID_OPENLIST_BASE_URL="http://127.0.0.1:1",
        NETDISK_RAPID_OPENLIST_TOKEN="ignored",
    )
    factory = NetdiskRapidRuntimeFactory(
        settings=settings,
        store=store or AsyncInMemoryNetdiskRapidStore(),
        source_registry=NativeProviderRegistry((provider,)),
        target_writer_factory=lambda *args, **kwargs: writer,
        spool_root=tmp_path / "spool",
    )
    return await factory.startup(FastAPI())


@pytest.mark.parametrize(
    "known_hash,hit,expected,downloads,uploads",
    [
        (True, True, "target_hash_rapid", 0, 0),
        (False, True, "target_hash_rapid", 1, 0),
        (False, False, "target_native_upload", 1, 1),
        (True, False, "target_native_upload", 1, 1),
    ],
)
async def test_project_entry_runs_without_openlist_and_downloads_once(tmp_path, known_hash, hit, expected, downloads, uploads):
    provider, writer = Provider(known_hash), Writer(hit)
    runtime = await build(tmp_path, provider, writer)
    try:
        listing = await runtime.facade.probe_share(raw_url="https://www.123pan.com/s/synthetic", password=None)
        assert listing.entries[0].ref == "file-1"
        receipts = await runtime.facade.submit_selection(
            raw_url="https://www.123pan.com/s/synthetic", password=None, refs=["file-1"], target_cid="100", target_type="115_normal"
        )
        await runtime.worker.join()
        task = await runtime.facade.get_task(receipts[0].task_id)
        assert task.status == "success" and task.transfer_mode == expected
        assert provider.content.downloads == downloads and writer.uploads == uploads
        assert not any((tmp_path / "spool").rglob("*.ready"))
    finally:
        await runtime.shutdown()


async def test_sdk_hash_reuse_during_upload_is_recorded_as_rapid(tmp_path):
    runtime = await build(tmp_path, Provider(False), Writer(False, upload_reused=True))
    try:
        receipt = await runtime.facade.submit_share(raw_url="https://www.123pan.com/s/synthetic", password=None, target_cid="100", target_type="115_normal")
        await runtime.worker.join()
        task = await runtime.facade.get_task(receipt.task_id)
        assert task.transfer_mode == "target_hash_rapid"
    finally:
        await runtime.shutdown()


async def test_runtime_cleanup_removes_expired_terminal_secrets_and_keeps_active_owner(tmp_path):
    import asyncio
    from datetime import timedelta

    from services.netdisk_connections.task_secrets import ShareAccessSecret, TaskSecretService
    from services.netdisk_rapid.credentials import RapidCredentialStore

    store = AsyncInMemoryNetdiskRapidStore()
    credentials = RapidCredentialStore(store)
    now = datetime.now(UTC)
    secrets = TaskSecretService(store=credentials, clock=lambda: now - timedelta(hours=2))
    refs = {}
    for task_id, status in (("finished", TaskStatus.SUCCESS), ("active", TaskStatus.UPLOADING)):
        refs[task_id] = await secrets.put(
            owner_type="task", owner_id=task_id, provider_id="pan123", secret=ShareAccessSecret(task_id), expires_at=now - timedelta(hours=1)
        )
        await store.create_task(
            TransferTaskRecord(
                task_id,
                "provider_share_entry",
                "123_share",
                "original",
                "/original.bin",
                "115_normal",
                "100",
                TransferMode.REJECT,
                MaterialMode.STRICT_RAPID,
                SourceStage.NATIVE,
                status,
                now,
                now,
                source_secret_ref=refs[task_id],
            )
        )
    # An active record outside the current native route remains readable and must keep its secret.
    runtime = await build(tmp_path, Provider(), Writer(), store=store)
    try:
        await asyncio.sleep(0.03)
        assert await runtime.credentials.get_task_secret(refs["finished"], owner_type="task", owner_id="finished", provider_id="pan123") is None
        assert await runtime.credentials.get_task_secret(refs["active"], owner_type="task", owner_id="active", provider_id="pan123") is not None
    finally:
        await runtime.shutdown()


async def test_retired_target_and_path_are_rejected_and_history_is_readable(tmp_path):
    store = AsyncInMemoryNetdiskRapidStore()
    now = datetime.now(UTC)
    old = TransferTaskRecord(
        "historical",
        "openlist_path",
        "openlist",
        "old",
        "/old.bin",
        "115_open",
        "100",
        TransferMode.REJECT,
        MaterialMode.REJECT,
        SourceStage.NONE,
        TaskStatus.PENDING,
        now,
        now,
    )
    await store.create_task(old)
    runtime = await build(tmp_path, Provider(), Writer(), store=store)
    try:
        assert (await runtime.facade.get_task("historical")).target_type == "115_open"
        assert (await store.get_task("historical")).status is TaskStatus.PENDING
        with pytest.raises(NetdiskRapidError) as error:
            await runtime.facade.submit_openlist_path(path="/old.bin", target_cid="100", target_type="115_normal")
        assert error.value.code == "OPENLIST_RETIRED"
        with pytest.raises(NetdiskRapidError) as error:
            await runtime.facade.submit_share(raw_url="https://www.123pan.com/s/synthetic", password=None, target_cid="100", target_type="115_open")
        assert error.value.code == "TARGET_TYPE_RETIRED"
    finally:
        await runtime.shutdown()


async def test_known_sha1_can_attempt_rapid_without_range_support(tmp_path):
    provider, writer = Provider(True), Writer(True)
    provider.content.supports_range = False
    runtime = await build(tmp_path, provider, writer)
    try:
        receipt = await runtime.facade.submit_share(raw_url="https://www.123pan.com/s/synthetic", password=None, target_cid="100", target_type="115_normal")
        await runtime.worker.join()
        assert (await runtime.facade.get_task(receipt.task_id)).status == "success"
        assert provider.content.downloads == 0 and writer.uploads == 0
    finally:
        await runtime.shutdown()


async def test_rapid_success_without_hash_reuse_is_not_reported_as_rapid(tmp_path):
    runtime = await build(tmp_path, Provider(), Writer(True, rapid_reused=False))
    try:
        receipt = await runtime.facade.submit_share(raw_url="https://www.123pan.com/s/synthetic", password=None, target_cid="100", target_type="115_normal")
        await runtime.worker.join()
        task = await runtime.facade.get_task(receipt.task_id)
        assert task.status == "failed" and task.error_code == "TARGET_RAPID_RECEIPT_INVALID"
    finally:
        await runtime.shutdown()


async def test_rapid_receipt_is_saved_before_temporary_verify_failure_and_retry(tmp_path):
    from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore

    class VerifyWriter(Writer):
        verify_ok = False

        async def verify(self, result, source):
            return self.verify_ok

    provider, writer = Provider(True), VerifyWriter(True)
    database = tmp_path / "runtime.db"
    runtime = await build(tmp_path, provider, writer, store=PersistentNetdiskRapidStore(database))
    receipt = await runtime.facade.submit_share(raw_url="https://www.123pan.com/s/synthetic", password=None, target_cid="100", target_type="115_normal")
    await runtime.worker.join()
    failed = await runtime.store.get_task(receipt.task_id)
    assert failed.status is TaskStatus.FAILED
    assert failed.error_code == "TARGET_UPLOAD_VERIFY_FAILED"
    checkpoint = UploadCheckpoint.from_json(failed.upload_checkpoint_json)
    assert checkpoint is not None and checkpoint.target_file_id == "123" and checkpoint.receipt_reused
    await runtime.shutdown()
    writer.verify_ok = True
    restarted = await build(tmp_path, provider, writer, store=PersistentNetdiskRapidStore(database))
    try:

        async def fail_resolve(*args, **kwargs):
            raise AssertionError("delivery receipt retry must not resolve the source again")

        provider.resolve = fail_resolve
        await restarted.facade.retry_task(receipt.task_id)
        await restarted.worker.join()
        assert (await restarted.facade.get_task(receipt.task_id)).status == "success"
        assert writer.rapids == 1 and writer.uploads == 0 and provider.content.downloads == 0
    finally:
        await restarted.shutdown()


@pytest.mark.parametrize("missing", [False, True])
async def test_delivered_receipt_cleans_managed_copy_without_share_password(tmp_path, missing):
    from datetime import timedelta

    from services.netdisk_connections.task_secrets import ShareAccessSecret, TaskSecretService
    from services.netdisk_rapid.credentials import RapidCredentialStore
    from services.netdisk_rapid.models import TemporaryResourceRecord
    from services.netdisk_rapid.native.executor import NativeRapidExecutor
    from services.netdisk_rapid.native.spool import SpoolStore

    now = datetime.now(UTC)
    store = AsyncInMemoryNetdiskRapidStore()
    credentials = RapidCredentialStore(store, settings=SimpleNamespace(CLOUD115_COOKIE="UID=synthetic"))
    await credentials.configure_source("quark", {"cookie": "synthetic-source"})
    secrets = TaskSecretService(store=credentials)
    secret_ref = await secrets.put(
        owner_type="task", owner_id="expired-cleanup", provider_id="quark", secret=ShareAccessSecret("expired"), expires_at=now - timedelta(seconds=1)
    )
    if missing:
        await secrets.delete(secret_ref)
    resource = await store.upsert_temp_resource(
        TemporaryResourceRecord(
            resource_id="owned-copy",
            resource_type="provider_saved_share",
            provider="quark",
            mount_path=None,
            file_id="copy",
            source_identity="original",
            expires_at=now + timedelta(hours=1),
            cleanup_status="pending",
            account_id="quark",
        )
    )
    task = TransferTaskRecord(
        "expired-cleanup",
        "provider_share_entry",
        "quark_share",
        "original",
        "/original.bin",
        "115_normal",
        "100",
        TransferMode.TARGET_HASH_RAPID,
        MaterialMode.STRICT_RAPID,
        SourceStage.NATIVE,
        TaskStatus.PREFLIGHTING,
        now,
        now,
        source_share_id="synthetic",
        source_entry_ref="file-1",
        source_entry_path="/original.bin",
        route_mode="native_only",
        source_account_id="quark",
        target_account_id="pan115",
        source_secret_ref=secret_ref,
        source_password_required=True,
        source_temp_resource_id=resource.resource_id,
        source_temp_resource_version=resource.lifecycle_version,
        upload_checkpoint_json=UploadCheckpoint(
            "",
            target_file_id="123",
            receipt_name="original.bin",
            receipt_size=Content.size,
            receipt_sha1=hashlib.sha1(Content.data).hexdigest().upper(),
            receipt_reused=True,
            target_cid="100",
        ).to_json(),
    )
    await store.create_task(task)
    deleted = []

    async def cleanup(temporary, credential, access_secret):
        assert temporary.resource_id == resource.resource_id
        assert credential.values["cookie"] == "synthetic-source" and access_secret is None
        deleted.append(temporary.resource_id)

    provider, writer = Provider(), Writer()
    provider.provider_id, provider.cleanup = "quark", cleanup
    executor = NativeRapidExecutor(
        store=store,
        source_registry=NativeProviderRegistry((provider,)),
        credential_resolver=credentials,
        task_secret_service=secrets,
        target_writer_factory=lambda *args, **kwargs: writer,
        spool_store=SpoolStore(tmp_path / "spool", max_bytes=1024, min_free_bytes=0),
        ordinary_upload_enabled=True,
    )
    result = await executor.execute(task, progress_sink=None, cancel_requested=lambda: False)
    assert result.success and deleted == [resource.resource_id]
    assert all(attempt.error_code != "NATIVE_SOURCE_CLEANUP_PENDING" for attempt in result.attempts)
    assert writer.rapids == writer.uploads == provider.content.downloads == 0


@pytest.mark.parametrize("missing", [False, True])
async def test_expired_or_missing_task_password_does_not_block_other_restart_tasks(tmp_path, missing):
    from datetime import timedelta

    from services.netdisk_connections.task_secrets import ShareAccessSecret, TaskSecretService
    from services.netdisk_rapid.credentials import RapidCredentialStore

    store = AsyncInMemoryNetdiskRapidStore()
    credentials = RapidCredentialStore(store)
    await credentials.initialize()
    secret_ref = "missing"
    if not missing:
        secret_ref = await TaskSecretService(store=credentials).put(
            owner_type="task",
            owner_id="expired",
            provider_id="pan123",
            secret=ShareAccessSecret("synthetic"),
            expires_at=datetime.now(UTC) - timedelta(seconds=1),
        )
    now = datetime.now(UTC)
    for task_id, password_required in (("expired", True), ("healthy", False)):
        await store.create_task(
            TransferTaskRecord(
                task_id,
                "provider_share_entry",
                "123_share",
                "original",
                "/original.bin",
                "115_normal",
                "100",
                TransferMode.REJECT,
                MaterialMode.STRICT_RAPID,
                SourceStage.NATIVE,
                TaskStatus.PENDING,
                now,
                now,
                source_share_id="synthetic",
                source_entry_ref="file-1",
                source_entry_path="/original.bin",
                route_mode="native_only",
                target_account_id="pan115",
                source_password_required=password_required,
                source_secret_ref=secret_ref if password_required else None,
            )
        )
    runtime = await build(tmp_path, Provider(), Writer(), store=store)
    try:
        await runtime.worker.join()
        assert (await runtime.facade.get_task("healthy")).status == "success"
        expired = await runtime.facade.get_task("expired")
        assert expired.status == "failed" and expired.error_code == "TASK_SECRET_UNAVAILABLE_AFTER_RESTART"
    finally:
        await runtime.shutdown()


@pytest.mark.parametrize("abort_ok,upload_id,completion_requested", [(True, "upload-1", False), (False, "upload-1", False), (False, "", True)])
async def test_failed_task_delete_cleans_upload_and_spool_before_removing_record(tmp_path, abort_ok, upload_id, completion_requested):
    from services.netdisk_rapid.native.spool import SpoolStore

    provider, writer = Provider(False), Writer(False)
    cancelled = []

    async def cancel(checkpoint):
        cancelled.append(checkpoint.upload_id)
        if not abort_ok:
            code = "TARGET_UPLOAD_OUTCOME_UNKNOWN" if checkpoint.completion_requested else "TARGET_UPLOAD_CANCEL_FAILED"
            raise NetdiskRapidError(code, "synthetic pending abort")

    writer.cancel = cancel
    store = AsyncInMemoryNetdiskRapidStore()
    now = datetime.now(UTC)
    ready = await SpoolStore(tmp_path / "spool", max_bytes=1024, min_free_bytes=0).materialize("delete", provider.content, expected_size=Content.size)
    record = TransferTaskRecord(
        "delete",
        "provider_share_entry",
        "123_share",
        "original",
        "/original.bin",
        "115_normal",
        "100",
        TransferMode.TARGET_NATIVE_UPLOAD,
        MaterialMode.STRICT_RAPID,
        SourceStage.NATIVE,
        TaskStatus.FAILED,
        now,
        now,
        source_share_id="synthetic",
        source_entry_ref="file-1",
        source_entry_path="/original.bin",
        route_mode="native_only",
        target_account_id="pan115",
        upload_checkpoint_json=UploadCheckpoint(upload_id, {"callback": "opaque"}, completion_requested=completion_requested).to_json(),
        spool_path=str(ready.path),
        spool_sha1=ready.sha1,
    )
    await store.create_task(record)
    runtime = await build(tmp_path, provider, writer, store=store)
    try:
        if abort_ok:
            assert await runtime.facade.delete_task(record.task_id) == record.task_id
            assert await store.get_task(record.task_id) is None
            assert not ready.path.exists()
        else:
            expected_code = "TARGET_UPLOAD_OUTCOME_UNKNOWN" if completion_requested else "TARGET_UPLOAD_CANCEL_FAILED"
            with pytest.raises(NetdiskRapidError, match=expected_code):
                await runtime.facade.delete_task(record.task_id)
            assert (await store.get_task(record.task_id)).upload_checkpoint_json == record.upload_checkpoint_json
            assert ready.path.exists()
        assert cancelled == [upload_id]
    finally:
        await runtime.shutdown()


async def test_cancel_during_hashing_stops_before_target_rapid_and_next_chunk(tmp_path):
    import asyncio

    started, resume = asyncio.Event(), asyncio.Event()
    provider, writer = Provider(False), Writer(True)
    read_chunks = []

    async def chunks(offset=0):
        read_chunks.append(1)
        yield Content.data[:5]
        started.set()
        await resume.wait()
        read_chunks.append(2)
        yield Content.data[5:]

    provider.content.iter_bytes = chunks
    runtime = await build(tmp_path, provider, writer)
    try:
        receipt = await runtime.facade.submit_share(raw_url="https://www.123pan.com/s/synthetic", password=None, target_cid="100", target_type="115_normal")
        await started.wait()
        await runtime.facade.cancel_task(receipt.task_id)
        resume.set()
        await runtime.worker.join()
        assert (await runtime.facade.get_task(receipt.task_id)).status == "cancelled"
        assert writer.rapids == 0 and writer.uploads == 0
        assert not any((tmp_path / "spool").rglob("*.ready"))
    finally:
        resume.set()
        await runtime.shutdown()


async def test_known_source_hash_mismatch_does_not_upload_changed_content(tmp_path):
    class AcceptingWriter(Writer):
        async def upload(self, source, cid, checkpoint, progress, *, checkpoint_sink):
            self.uploads += 1
            return TargetWriteResult(True, "123", source.name, source.size, source.hashes.sha1)

    provider, writer = Provider(True), AcceptingWriter(False)

    async def wrong_chunks(offset=0):
        provider.content.downloads += 1
        yield b"X" * Content.size

    provider.content.iter_bytes = wrong_chunks
    runtime = await build(tmp_path, provider, writer)
    try:
        receipt = await runtime.facade.submit_share(raw_url="https://www.123pan.com/s/synthetic", password=None, target_cid="100", target_type="115_normal")
        await runtime.worker.join()
        task = await runtime.facade.get_task(receipt.task_id)
        assert task.status == "failed" and task.error_code == "SOURCE_HASH_MISMATCH"
        assert writer.uploads == 0
        assert not any((tmp_path / "spool").rglob("*.ready"))
    finally:
        await runtime.shutdown()


async def test_verified_delivery_restart_does_not_download_or_write_again(tmp_path):
    from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore

    class ReceiptWriter(Writer):
        async def upload(self, source, cid, checkpoint, progress, *, checkpoint_sink):
            if checkpoint is not None and checkpoint.target_file_id:
                return TargetWriteResult(True, checkpoint.target_file_id, source.name, source.size, source.hashes.sha1)
            result = await super().upload(source, cid, checkpoint, progress, checkpoint_sink=checkpoint_sink)
            await checkpoint_sink(UploadCheckpoint("upload", {}, target_file_id=result.target_file_id))
            return result

    provider, writer = Provider(False), ReceiptWriter(False)
    database = tmp_path / "runtime.db"
    store = PersistentNetdiskRapidStore(database)
    runtime = await build(tmp_path, provider, writer, store=store)
    receipt = await runtime.facade.submit_share(raw_url="https://www.123pan.com/s/synthetic", password=None, target_cid="100", target_type="115_normal")
    await runtime.worker.join()
    completed = await store.get_task(receipt.task_id)
    assert completed.status is TaskStatus.SUCCESS
    assert writer.uploads == 1 and provider.content.downloads == 1
    # Simulate a process stopping after target verification but before its terminal commit.
    await store.update_task(receipt.task_id, TransferTaskPatch(status=TaskStatus.UPLOADING))
    await runtime.shutdown()
    restarted = await build(tmp_path, provider, writer, store=PersistentNetdiskRapidStore(database))
    try:
        await restarted.worker.join()
        assert (await restarted.facade.get_task(receipt.task_id)).status == "success"
        assert writer.uploads == 1 and provider.content.downloads == 1
    finally:
        await restarted.shutdown()


async def test_upload_retry_with_ready_spool_never_resolves_or_saves_source_again(tmp_path):
    class InterruptedWriter(Writer):
        async def upload(self, source, cid, checkpoint, progress, *, checkpoint_sink):
            if checkpoint is None:
                self.uploads += 1
                await checkpoint_sink(UploadCheckpoint("multipart", {"callback": "opaque"}))
                raise NetdiskRapidError("TARGET_UPLOAD_INTERRUPTED", "synthetic interruption")
            return await super().upload(source, cid, checkpoint, progress, checkpoint_sink=checkpoint_sink)

    provider, writer = Provider(False), InterruptedWriter(False)
    runtime = await build(tmp_path, provider, writer)
    try:
        receipt = await runtime.facade.submit_share(raw_url="https://www.123pan.com/s/synthetic", password=None, target_cid="100", target_type="115_normal")
        await runtime.worker.join()
        assert (await runtime.facade.get_task(receipt.task_id)).status == "failed"

        async def expired_source(*args, **kwargs):
            raise NetdiskRapidError("NATIVE_SHARE_EXPIRED", "source is unavailable now")

        provider.resolve = expired_source
        await runtime.facade.retry_task(receipt.task_id)
        await runtime.worker.join()
        assert (await runtime.facade.get_task(receipt.task_id)).status == "success"
        assert writer.uploads == 2 and writer.rapids == 1 and provider.content.downloads == 1
    finally:
        await runtime.shutdown()


async def test_password_task_retry_reuses_saved_secret_and_ready_bytes(tmp_path):
    class InterruptedWriter(Writer):
        async def upload(self, source, cid, checkpoint, progress, *, checkpoint_sink):
            if checkpoint is None:
                self.uploads += 1
                await checkpoint_sink(UploadCheckpoint("multipart", {"callback": "opaque"}))
                raise NetdiskRapidError("TARGET_UPLOAD_INTERRUPTED", "synthetic interruption")
            return await super().upload(source, cid, checkpoint, progress, checkpoint_sink=checkpoint_sink)

    provider, writer = Provider(False), InterruptedWriter(False)
    runtime = await build(tmp_path, provider, writer)
    try:
        receipt = await runtime.facade.submit_share(
            raw_url="https://www.123pan.com/s/synthetic", password="synthetic-code", target_cid="100", target_type="115_normal"
        )
        await runtime.worker.join()
        assert (await runtime.facade.get_task(receipt.task_id)).status == "failed"
        await runtime.facade.retry_task(receipt.task_id)
        await runtime.worker.join()
        assert (await runtime.facade.get_task(receipt.task_id)).status == "success"
        assert writer.uploads == 2 and provider.content.downloads == 1
    finally:
        await runtime.shutdown()


async def test_password_retry_without_local_content_keeps_existing_secret(tmp_path):
    class CheckingProvider(Provider):
        async def resolve(self, task, credential, access_secret):
            assert access_secret.password == "synthetic-code"
            return await super().resolve(task, credential, access_secret)

    class RetryWriter(Writer):
        unavailable = True

        async def rapid(self, source, cid):
            if self.unavailable:
                return TargetWriteResult(False, None, source.name, source.size, source.hashes.sha1, error_code="TARGET_RATE_LIMITED")
            return await super().rapid(source, cid)

    provider, writer = CheckingProvider(True), RetryWriter(True)
    runtime = await build(tmp_path, provider, writer)
    try:
        receipt = await runtime.facade.submit_share(
            raw_url="https://www.123pan.com/s/synthetic", password="synthetic-code", target_cid="100", target_type="115_normal"
        )
        await runtime.worker.join()
        old_ref = (await runtime.store.get_task(receipt.task_id)).source_secret_ref
        writer.unavailable = False
        await runtime.facade.retry_task(receipt.task_id)
        await runtime.worker.join()
        task = await runtime.store.get_task(receipt.task_id)
        assert task.status is TaskStatus.SUCCESS
        assert task.source_secret_ref == old_ref
    finally:
        await runtime.shutdown()


async def test_failed_cancel_recovery_does_not_block_other_pending_tasks(tmp_path):
    store = AsyncInMemoryNetdiskRapidStore()
    now = datetime.now(UTC)
    provider, writer = Provider(), Writer()

    async def failed_cancel(checkpoint):
        raise NetdiskRapidError("TARGET_UPLOAD_OUTCOME_UNKNOWN", "completion needs verification")

    writer.cancel = failed_cancel
    for task_id, status in (("uncertain-cancel", TaskStatus.CANCEL_REQUESTED), ("healthy", TaskStatus.PENDING)):
        await store.create_task(
            TransferTaskRecord(
                task_id,
                "provider_share_entry",
                "123_share",
                "original",
                "/original.bin",
                "115_normal",
                "100",
                TransferMode.REJECT,
                MaterialMode.STRICT_RAPID,
                SourceStage.NATIVE,
                status,
                now,
                now,
                source_share_id="synthetic",
                source_entry_ref="file-1",
                source_entry_path="/original.bin",
                route_mode="native_only",
                target_account_id="pan115",
                upload_checkpoint_json=UploadCheckpoint("upload", {"callback": "opaque"}, completion_requested=True).to_json()
                if task_id == "uncertain-cancel"
                else None,
            )
        )
    runtime = await build(tmp_path, provider, writer, store=store)
    try:
        await runtime.worker.join()
        assert (await runtime.facade.get_task("healthy")).status == "success"
        failed = await runtime.store.get_task("uncertain-cancel")
        assert failed.status is TaskStatus.FAILED and failed.error_code == "TARGET_UPLOAD_OUTCOME_UNKNOWN"
        assert UploadCheckpoint.from_json(failed.upload_checkpoint_json).completion_requested is True
    finally:
        await runtime.shutdown()


async def test_direct_native_submit_rejects_retired_target_before_task_creation(tmp_path):
    runtime = await build(tmp_path, Provider(), Writer())
    try:
        with pytest.raises(NetdiskRapidError, match="TARGET_TYPE_RETIRED"):
            await runtime.facade.submit_native_entry(
                provider_id="pan123",
                source_share_id="synthetic",
                source_entry_ref="file-1",
                source_entry_path="/original.bin",
                password=None,
                target_cid="100",
                target_type="115_open",
            )
        assert await runtime.store.list_tasks(limit=50, cursor=None, status=None) == ((), None)
    finally:
        await runtime.shutdown()


async def test_non_range_701_proof_material_downloads_once_then_retries_rapid(tmp_path):
    class ProofWriter(Writer):
        async def rapid(self, source, cid):
            if not source.content.supports_range:
                self.rapids += 1
                return TargetWriteResult(
                    False, None, source.name, source.size, source.hashes.sha1, error_code="TARGET_SIGN_CHECK_REQUIRED_BUT_RANGE_UNAVAILABLE"
                )
            return await super().rapid(source, cid)

    provider, writer = Provider(True), ProofWriter(True)
    provider.content.supports_range = False
    runtime = await build(tmp_path, provider, writer)
    try:
        receipt = await runtime.facade.submit_share(raw_url="https://www.123pan.com/s/synthetic", password=None, target_cid="100", target_type="115_normal")
        await runtime.worker.join()
        task = await runtime.facade.get_task(receipt.task_id)
        assert task.status == "success" and task.transfer_mode == "target_hash_rapid"
        assert provider.content.downloads == 1 and writer.rapids == 2 and writer.uploads == 0
    finally:
        await runtime.shutdown()


async def test_upload_checkpoint_is_cancelled_after_restart_before_reusing_bytes(tmp_path):
    from services.netdisk_rapid.native.spool import SpoolStore
    from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore

    provider, writer = Provider(False), Writer(False)
    cancelled = []

    async def cancel(checkpoint):
        cancelled.append(checkpoint.upload_id)

    writer.cancel = cancel
    store = PersistentNetdiskRapidStore(tmp_path / "runtime.db")
    now = datetime.now(UTC)
    record = TransferTaskRecord(
        "cancel-test",
        "provider_share_entry",
        "123_share",
        "original",
        "/original.bin",
        "115_normal",
        "100",
        TransferMode.TARGET_NATIVE_UPLOAD,
        MaterialMode.STRICT_RAPID,
        SourceStage.NATIVE,
        TaskStatus.CANCEL_REQUESTED,
        now,
        now,
        source_share_id="synthetic",
        source_entry_ref="file-1",
        source_entry_path="/original.bin",
        target_account_id="pan115",
        route_mode="native_only",
        upload_checkpoint_json=UploadCheckpoint("upload-1", {"callback": "opaque"}).to_json(),
    )
    await store.create_task(record)
    ready = await SpoolStore(tmp_path / "spool", max_bytes=1024**2, min_free_bytes=0).materialize(
        record.task_id, provider.content, expected_size=provider.content.size
    )
    await store.update_task(record.task_id, TransferTaskPatch(spool_path=str(ready.path), spool_sha1=ready.sha1))
    runtime = await build(tmp_path, provider, writer, store=PersistentNetdiskRapidStore(tmp_path / "runtime.db"))
    try:
        await runtime.worker.join()
        assert cancelled == ["upload-1"]
        assert not ready.path.exists()
        assert (await runtime.facade.get_task(record.task_id)).status == "cancelled"
    finally:
        await runtime.shutdown()
