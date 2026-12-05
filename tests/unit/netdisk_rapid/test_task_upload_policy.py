from __future__ import annotations

import asyncio

import pytest

from services.netdisk_rapid.models import TaskStatus, TransferTaskPatch
from services.netdisk_rapid.native.content import UploadCheckpoint
from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore
from tests.unit.netdisk_rapid.test_idempotent_submission import request
from tests.unit.netdisk_rapid.test_python_runtime import Provider, Writer, build

pytestmark = pytest.mark.asyncio


async def test_single_executor_enforces_task_policy_without_disabling_ordinary_entry(tmp_path):
    provider, writer = Provider(sha1=False), Writer(hit=False)
    runtime = await build(tmp_path, provider, writer)
    try:
        params = request(password=None)
        ordinary = {key: value for key, value in params.items() if key not in {"request_key", "payload_digest", "allow_ordinary_upload"}}
        restricted, allowed = await asyncio.gather(
            runtime.facade.submit_native_entry_idempotent(**params),
            runtime.facade.submit_native_entry(**ordinary),
        )
        await runtime.worker.join()
        denied = await runtime.facade.get_task(restricted.task_id)
        permitted = await runtime.facade.get_task(allowed.task_id)
        assert denied.status == "failed" and denied.error_code == "RAPID_MISS"
        assert permitted.status == "success"
        assert writer.rapids == 2 and writer.uploads == 1
        assert provider.content.downloads == 2
        assert (await runtime.task_service.store.get_task(restricted.task_id)).upload_checkpoint_json is None
    finally:
        await runtime.shutdown()


async def test_recovery_preserves_false_and_refuses_existing_ordinary_upload_checkpoint(tmp_path):
    store = PersistentNetdiskRapidStore(tmp_path / "rapid.db")
    runtime = await build(tmp_path, Provider(), Writer(hit=False), store=store)
    try:
        receipt = await runtime.facade.submit_native_entry_idempotent(**request(password=None))
        await runtime.worker.join()
        checkpoint = UploadCheckpoint("ordinary-session").to_json()
        await store.update_task(receipt.task_id, TransferTaskPatch(status=TaskStatus.PENDING, upload_checkpoint_json=checkpoint))
    finally:
        await runtime.shutdown()

    reopened = PersistentNetdiskRapidStore(tmp_path / "rapid.db")
    writer = Writer(hit=False)
    runtime = await build(tmp_path, Provider(), writer, store=reopened)
    try:
        await runtime.worker.join()
        task = await reopened.get_task(receipt.task_id)
        assert task.allow_ordinary_upload is False
        assert task.status is TaskStatus.FAILED and task.error_code == "RAPID_UPLOAD_POLICY_CONFLICT"
        assert task.upload_checkpoint_json == checkpoint
        assert writer.uploads == 0 and writer.rapids == 0
    finally:
        await runtime.shutdown()


async def test_cookie_change_while_task_is_pending_blocks_target_write(tmp_path, monkeypatch):
    runtime = await build(tmp_path, Provider(), Writer(hit=True))
    service, worker = runtime.task_service, runtime.worker
    writer = Writer(hit=True)
    service.native_executor.target_writer_factory = lambda *args, **kwargs: writer

    async def delay_enqueue(_):
        pass

    try:
        original = service._enqueue
        monkeypatch.setattr(service, "_enqueue", delay_enqueue)
        fingerprint = await runtime.facade.target_credential_fingerprint("pan115")
        pending = await runtime.facade.submit_native_entry_idempotent(**request(password=None, target_credential_fingerprint=fingerprint))
        runtime.credentials.settings.CLOUD115_COOKIE = "UID=different"
        await original(pending.task_id)
        await worker.join()
        task = await runtime.facade.get_task(pending.task_id)
        assert task.status == "failed" and task.error_code == "ACCOUNT_IDENTITY_CHANGED"
        assert writer.rapids == 0 and writer.uploads == 0
    finally:
        await runtime.shutdown()
