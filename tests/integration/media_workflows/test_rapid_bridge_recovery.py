from __future__ import annotations

import hashlib
from dataclasses import replace

import pytest
import pytest_asyncio

from domain.media_workflows.acquisition import SourceCandidate, TransferRequest
from domain.media_workflows.library import CloudEntry, MediaEvidence
from domain.media_workflows.models import CommandContext, JobCommand
from integrations.media_workflows.credentials import credential_ref
from integrations.media_workflows.secret_vault import MediaSecretVault
from services.media_workflows.db import Db
from services.media_workflows.migrations import apply_migrations
from services.media_workflows.stores.jobs import JobStore
from services.media_workflows.stores.receipts import ReceiptStore
from services.media_workflows.stores.secrets import SecretsStore
from services.netdisk_rapid.models import TaskStatus, TransferTaskPatch
from services.netdisk_rapid.persistent_store import PersistentNetdiskRapidStore
from tests.media_workflows_fake_drive import FakeDrive
from tests.unit.netdisk_rapid.test_python_runtime import Content, Provider, Writer, build

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def bridge_state(tmp_path):
    path = tmp_path / "media.db"
    await apply_migrations(path)
    vault = MediaSecretVault.initialize(path)
    db = await Db.open(path)
    jobs = JobStore(db)
    receipts = ReceiptStore(db, jobs)
    fingerprint = hashlib.sha1(Content.data).hexdigest()
    drive = FakeDrive()
    target = CloudEntry("binding", "123", "100", "original.bin", False, Content.size, fingerprint, None, None)
    drive.add(target)
    try:
        await db.execute("INSERT INTO mw_bindings VALUES ('binding','pan115','principal:binding',?,1,'verified',1,1)", (credential_ref("UID=synthetic"),))
        command = CommandContext("system:test", "system", "req", "trace", "native:test")
        receipt = await jobs.create(JobCommand("transfer.execute", "binding", "one", {}, 1, "library:default", command))
        claim = await jobs.claim("test", jobs.clock(), 60_000)
        await jobs.checkpoint(claim, "rapid", {})
        async with db.transaction() as tx:
            await receipts.prepare_in(
                tx,
                "op",
                receipt.job_id,
                "rapid",
                "rapid",
                {
                    "target_binding_id": "binding",
                    "target_parent_id": "100",
                    "expected_size": Content.size,
                    "expected_sha1": fingerprint,
                },
                "intent",
            )
        payload = TransferRequest(
            "op",
            SourceCandidate(
                "candidate",
                "pan123",
                {"share_id": "synthetic", "entry_ref": "file-1", "entry_path": "/original.bin"},
                None,
                MediaEvidence("Film", None, (), {}, 1, ()),
                Content.size,
                fingerprint,
                (),
            ),
            "binding",
            "100",
            "library:default",
        )
        yield db, SecretsStore(db, vault), drive, payload, target
    finally:
        await db.close()


async def test_ready_rapid_row_resolves_after_media_backfill_is_lost(tmp_path, bridge_state, monkeypatch):
    from integrations.media_workflows.rapid_transfer import RapidTransferAdapter
    from services.media_workflows.stores.external_tasks import ExternalTaskStore

    db, secrets, drive, request, target = bridge_state
    path = tmp_path / "rapid.db"
    writer = Writer()
    runtime = await build(tmp_path, Provider(), writer, store=PersistentNetdiskRapidStore(path))
    external = ExternalTaskStore(db)
    bridge = RapidTransferAdapter(runtime.facade, external, secrets, drive)

    async def interrupted(*args, **kwargs):
        raise RuntimeError("interrupted before new database backfill")

    try:
        monkeypatch.setattr(external, "observe", interrupted)
        with pytest.raises(RuntimeError, match="before new database backfill"):
            await bridge.ensure_submitted(request)
        await runtime.worker.join()
        assert await db.fetchone("SELECT * FROM mw_external_tasks") is None
        original = await runtime.facade.get_submission_by_key("media:op")
        assert original["task_status"] == "success"
    finally:
        await runtime.shutdown()

    restarted = await build(tmp_path, Provider(), writer, store=PersistentNetdiskRapidStore(path))
    try:
        bridge = RapidTransferAdapter(restarted.facade, ExternalTaskStore(db), secrets, drive)
        verified = await bridge.reconcile("op")
        assert verified.state == "verified" and verified.target == target
        assert verified.external_task_id == original["task_id"] and writer.rapids == 1
        assert len(await db.fetchall("SELECT * FROM mw_external_tasks")) == 1

        drive.add(replace(target, parent_id="elsewhere"))
        mismatched = await bridge.reconcile("op")
        assert mismatched.state == "unknown" and mismatched.error_code == "TRANSFER_VERIFICATION_FAILED"
        assert writer.rapids == 1
    finally:
        await restarted.shutdown()


async def test_target_credentials_must_match_persisted_media_binding(tmp_path, bridge_state):
    from domain.media_workflows.errors import MediaWorkflowError
    from integrations.media_workflows.rapid_transfer import RapidTransferAdapter
    from services.media_workflows.stores.external_tasks import ExternalTaskStore

    db, secrets, drive, request, _ = bridge_state
    await db.execute("UPDATE mw_bindings SET credential_ref=? WHERE binding_id='binding'", (credential_ref("UID=other"),))
    runtime = await build(tmp_path, Provider(), Writer())
    try:
        bridge = RapidTransferAdapter(runtime.facade, ExternalTaskStore(db), secrets, drive)
        with pytest.raises(MediaWorkflowError) as error:
            await bridge.ensure_submitted(request)
        assert error.value.code == "ACCOUNT_IDENTITY_CHANGED"
        assert await runtime.facade.get_submission_by_key("media:op") is None
    finally:
        await runtime.shutdown()


async def test_existing_external_association_prevents_republishing_an_absent_rapid_key(tmp_path, bridge_state, monkeypatch):
    from integrations.media_workflows.rapid_transfer import RapidTransferAdapter
    from services.media_workflows.stores.external_tasks import ExternalTaskStore

    db, secrets, drive, request, _ = bridge_state
    external = ExternalTaskStore(db)
    writer = Writer()
    runtime = await build(tmp_path, Provider(), writer, store=PersistentNetdiskRapidStore(tmp_path / "original-rapid.db"))
    try:
        bridge = RapidTransferAdapter(runtime.facade, external, secrets, drive)
        submitted = await bridge.ensure_submitted(request)
        await runtime.worker.join()
        assert (await external.get("op"))["external_task_id"] == submitted.external_task_id
    finally:
        await runtime.shutdown()

    restarted = await build(tmp_path, Provider(), writer, store=PersistentNetdiskRapidStore(tmp_path / "empty-rapid.db"))
    try:
        bridge = RapidTransferAdapter(restarted.facade, external, secrets, drive)

        async def forbidden(**kwargs):
            pytest.fail("an operation with a recorded Rapid task must never make a new submission")

        monkeypatch.setattr(restarted.facade, "submit_native_entry_idempotent", forbidden)
        observed = await bridge.ensure_submitted(request)
        assert observed.state == "unknown" and observed.external_task_id == submitted.external_task_id
        cancelled = await bridge.request_cancel("op")
        assert cancelled.state == "unknown" and cancelled.external_task_id == submitted.external_task_id
        assert not await restarted.facade.list_tasks(limit=10) and writer.rapids == 1
    finally:
        await restarted.shutdown()


async def test_cancelled_rapid_task_exposes_late_verified_target_without_success(tmp_path, bridge_state):
    from integrations.media_workflows.rapid_transfer import RapidTransferAdapter
    from services.media_workflows.stores.external_tasks import ExternalTaskStore

    db, secrets, drive, request, target = bridge_state
    runtime = await build(tmp_path, Provider(), Writer())
    try:
        bridge = RapidTransferAdapter(runtime.facade, ExternalTaskStore(db), secrets, drive)
        submitted = await bridge.ensure_submitted(request)
        await runtime.worker.join()
        await runtime.task_service.store.update_task(submitted.external_task_id, TransferTaskPatch(status=TaskStatus.CANCELLED))
        late = await bridge.request_cancel("op")
        assert late.state == "cancelled" and late.target == target
        await runtime.task_service.store.update_task(submitted.external_task_id, TransferTaskPatch(status=TaskStatus.SUCCESS))
        replay = await bridge.reconcile("op")
        assert replay.state == "cancelled" and replay.target == target
        row = await db.fetchone("SELECT state,receipt_json FROM mw_external_tasks")
        assert row["state"] == "cancelled" and "late_target" in row["receipt_json"]
    finally:
        await runtime.shutdown()
