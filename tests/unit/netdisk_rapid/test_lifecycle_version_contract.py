from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import (
    BatchExpansionStatus,
    BatchStatus,
    BatchTaskRecord,
    MaterialMode,
    SourceStage,
    TaskStatus,
    TemporaryResourceRecord,
    TempResourceOwnerRecord,
    TransferMode,
    TransferTaskRecord,
)
from services.netdisk_rapid.persistent_store import _decode_batch, _decode_owner, _decode_task, _decode_temp, _encode


def records():
    now = datetime.now(UTC)
    task = TransferTaskRecord(
        "task-1",
        "openlist_path",
        "quark_share",
        "source-1",
        "/mount/a.mkv",
        "115_normal",
        "0",
        TransferMode.REJECT,
        MaterialMode.REJECT,
        SourceStage.NONE,
        TaskStatus.PENDING,
        now,
        now,
        source_temp_resource_id="resource-1",
        source_temp_resource_version=1,
    )
    batch = BatchTaskRecord(
        "batch-1",
        BatchStatus.PENDING,
        BatchExpansionStatus.PENDING,
        "115_normal",
        "0",
        "/mount",
        now,
        now,
        source_temp_resource_id="resource-1",
        source_temp_resource_version=1,
    )
    resource = TemporaryResourceRecord(
        "resource-1",
        "openlist_storage",
        "quark_share",
        "/mount",
        "storage-1",
        "source-1",
        now + timedelta(hours=1),
        "pending",
        lifecycle_version=1,
    )
    owner = TempResourceOwnerRecord("resource-1", "task-1", now + timedelta(hours=1), lifecycle_version=1)
    return task, batch, resource, owner


@pytest.mark.parametrize("invalid", [True, -1, "1"])
@pytest.mark.parametrize(
    ("index", "decoder", "field"),
    [
        (0, _decode_task, "source_temp_resource_version"),
        (1, _decode_batch, "source_temp_resource_version"),
        (2, _decode_temp, "lifecycle_version"),
        (3, _decode_owner, "lifecycle_version"),
    ],
)
def test_explicit_invalid_lifecycle_versions_are_rejected(index, decoder, field, invalid) -> None:
    payload = _encode(records()[index])
    payload[field] = invalid

    with pytest.raises(NetdiskRapidError) as exc_info:
        decoder(payload)

    assert exc_info.value.code == "PERSISTENT_STATE_INVALID"


def test_missing_legacy_version_fields_keep_v0_defaults() -> None:
    task, batch, resource, owner = records()
    task_payload = _encode(replace(task, source_temp_resource_version=None))
    batch_payload = _encode(replace(batch, source_temp_resource_version=None))
    resource_payload = _encode(resource)
    owner_payload = _encode(owner)
    resource_payload.pop("lifecycle_version")
    owner_payload.pop("lifecycle_version")

    assert _decode_task(task_payload).source_temp_resource_version is None
    assert _decode_batch(batch_payload).source_temp_resource_version is None
    assert _decode_temp(resource_payload).lifecycle_version == 0
    assert _decode_owner(owner_payload).lifecycle_version == 0
