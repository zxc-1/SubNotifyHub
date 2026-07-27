from datetime import UTC, datetime, timedelta

import services.netdisk_rapid.models as rapid_models
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import (
    BatchExpansionStatus,
    BatchStatus,
    BatchTaskRecord,
    HashBundle,
    MaterialMode,
    OpenListInput,
    SourceCapability,
    SourceDisposition,
    SourceObject,
    SourceStage,
    TaskStatus,
    TemporaryResourceRecord,
    TransferAttemptRecord,
    TransferMode,
    TransferTaskRecord,
)
from services.netdisk_rapid.task_service import batch_view


def test_error_exposes_stable_code():
    err = NetdiskRapidError("SOURCE_SHARE_PARSE_FAILED", "bad url")

    assert err.code == "SOURCE_SHARE_PARSE_FAILED"
    assert str(err) == "SOURCE_SHARE_PARSE_FAILED: bad url"


def test_transfer_modes_are_explicit_strings():
    assert TransferMode.TARGET_HASH_RAPID.value == "target_hash_rapid"
    assert TransferMode.SAME_PROVIDER_RECEIVE.value == "same_provider_receive"
    assert TransferMode.HYBRID_HASH_THEN_RAPID.value == "hybrid_hash_then_rapid"
    assert TransferMode.RAPID_THEN_UPLOAD.value == "rapid_then_upload"
    assert TransferMode.OPENLIST_MOVE.value == "openlist_move"
    assert TransferMode.REJECT.value == "reject"


def test_openlist_ingest_contract_uses_explicit_source_and_operation_values():
    assert rapid_models.SourceDisposition.OWNED_TEMPORARY.value == "owned_temporary"
    assert rapid_models.SourceDisposition.TEMPORARY_READONLY_MOUNT.value == "temporary_readonly_mount"
    assert rapid_models.SourceDisposition.PERSISTENT_PATH.value == "persistent_path"
    assert rapid_models.OpenListTransferOperation.COPY.value == "copy"
    assert rapid_models.OpenListTransferOperation.MOVE.value == "move"
    assert rapid_models.TransferMode.OPENLIST_COPY.value == "openlist_copy"


def test_batch_task_record_keeps_managed_source_fields_internal() -> None:
    now = datetime.now(UTC)
    record = BatchTaskRecord(
        batch_id="batch-1",
        status=BatchStatus.PENDING,
        expansion_status=BatchExpansionStatus.PENDING,
        target_type="115_normal",
        target_cid="0",
        source_path="/mount/Season",
        created_at=now,
        updated_at=now,
        provider="guangya_share",
        source_disposition=SourceDisposition.TEMPORARY_READONLY_MOUNT,
        source_temp_resource_id="openlist-dynamic:guangya_share:hash",
    )

    assert record.provider == "guangya_share"
    assert record.source_disposition is SourceDisposition.TEMPORARY_READONLY_MOUNT
    assert record.source_temp_resource_id == "openlist-dynamic:guangya_share:hash"
    view = batch_view(record)
    assert not hasattr(view, "provider")
    assert not hasattr(view, "source_disposition")
    assert not hasattr(view, "source_temp_resource_id")


def test_openlist_move_status_is_an_explicit_string():
    assert TaskStatus.MOVING.value == "moving"


def test_hash_bundle_does_not_treat_md5_or_gcid_as_sha1():
    hashes = HashBundle(md5="b" * 32, gcid="G" * 40, provenance="native_share")

    assert hashes.sha1 is None
    assert hashes.md5 == "b" * 32
    assert hashes.gcid == "G" * 40


def test_source_object_records_capability_and_hashes():
    obj = SourceObject(
        provider="openlist",
        identity="openlist:http://local:/a.bin:6",
        path="/a.bin",
        name="a.bin",
        size=6,
        is_dir=False,
        hashes=HashBundle(sha1="A" * 40, provenance="openlist"),
        capability=SourceCapability(can_read_range=True, can_get_download_link=True),
        link_url="https://example.invalid/a.bin",
        link_headers={"User-Agent": "test"},
    )

    assert obj.hashes.sha1 == "A" * 40
    assert obj.capability.can_read_range is True


def test_openlist_input_supports_only_path_and_share_entries():
    path_input = OpenListInput(kind="path", path="/movies", share_id=None, password=None, provider=None)
    share_input = OpenListInput(kind="share", path=None, share_id="sid", password="pw", provider=None)

    assert path_input.kind == "path"
    assert share_input.share_id == "sid"


def test_attempt_and_task_records_keep_audit_fields():
    now = datetime.now(UTC)
    attempt = TransferAttemptRecord(
        TransferMode.TARGET_HASH_RAPID,
        "TARGET_RAPID_MISS",
        "miss",
        MaterialMode.STRICT_RAPID,
        SourceStage.OPENLIST,
        "openlist.sha1",
    )
    record = TransferTaskRecord(
        task_id="task-1",
        source_type="share_url",
        provider="115_share",
        source_identity="native:115_share:swn123:fid:100",
        source_path="fid",
        target_type="115_normal",
        target_cid="0",
        transfer_mode=TransferMode.TARGET_HASH_RAPID,
        material_mode=MaterialMode.STRICT_RAPID,
        source_stage=SourceStage.OPENLIST,
        status=TaskStatus.PENDING,
        created_at=now,
        updated_at=now,
    )

    assert attempt.material_mode is MaterialMode.STRICT_RAPID
    assert attempt.source_stage is SourceStage.OPENLIST
    assert attempt.reason == "openlist.sha1"
    assert record.created_at == now
    assert record.updated_at == now


def test_temporary_resource_record_has_cleanup_state():
    expires = datetime.now(UTC) + timedelta(minutes=15)
    record = TemporaryResourceRecord(
        resource_id="tmp-1",
        resource_type="openlist_storage",
        provider="quark_share",
        mount_path="/tmp/quark",
        file_id=None,
        source_identity="quark_share:qid",
        expires_at=expires,
        cleanup_status="pending",
    )

    assert record.cleanup_status == "pending"
    assert record.expires_at == expires
    assert MaterialMode.STRICT_RAPID.value == "strict_rapid"
    assert SourceStage.OPENLIST.value == "openlist"
