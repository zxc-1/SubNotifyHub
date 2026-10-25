from __future__ import annotations

import hashlib
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from services.netdisk_rapid.models import MaterialMode, SourceStage, TaskStatus, TemporaryResourceRecord, TransferMode, TransferTaskRecord
from services.netdisk_rapid.task_store import AsyncInMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("provider", ["baidu", "cloud189", "thunder"])
async def test_running_task_protects_unattached_source_checkpoint(provider):
    now = datetime.now(UTC)
    store = AsyncInMemoryNetdiskRapidStore()
    task = TransferTaskRecord(
        "owner",
        "provider_share_entry",
        provider,
        "source",
        "/original",
        "115_normal",
        "100",
        TransferMode.REJECT,
        MaterialMode.REJECT,
        SourceStage.NATIVE,
        TaskStatus.PROBING_NATIVE,
        now,
        now,
        source_share_id="share",
        source_entry_ref="original",
        source_entry_path="/original",
        source_account_id=provider,
        source_credential_revision=1,
    )
    await store.create_task(task)
    key = hashlib.sha256(f"{task.task_id}\0{task.source_share_id}\0{task.source_entry_ref}".encode()).hexdigest()[:32]
    resource = TemporaryResourceRecord(
        f"native-{provider}-saved:{key}",
        "provider_saved_share",
        provider,
        None,
        None,
        task.source_identity,
        now - timedelta(seconds=1),
        "pending",
        initialization_pending=True,
        account_id=provider,
        credential_revision=1,
        provider_state={"owner_id": task.task_id, "share_id": task.source_share_id, "source_file_id": task.source_entry_ref, "size": 3, "phase": "requested"},
    )
    await store.upsert_temp_resource(resource)
    assert await store.list_due_temp_resources(now, limit=10) == ()
    await store.create_task(replace(task, status=TaskStatus.FAILED))
    assert len(await store.list_due_temp_resources(now, limit=10)) == 1
