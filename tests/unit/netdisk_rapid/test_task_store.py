from datetime import UTC, datetime

from services.netdisk_rapid.models import MaterialMode, SourceStage, TaskStatus, TransferMode, TransferTaskRecord
from services.netdisk_rapid.task_store import InMemoryNetdiskRapidStore


def task(task_id="task-1"):
    now = datetime.now(UTC)
    return TransferTaskRecord(
        task_id=task_id,
        source_type="share_url",
        provider="115_share",
        source_identity="native:115_share:swn123:fid:100",
        source_path="fid",
        target_type="115_normal",
        target_cid="0",
        transfer_mode=TransferMode.SAME_PROVIDER_RECEIVE,
        material_mode=MaterialMode.REJECT,
        source_stage=SourceStage.NATIVE,
        status=TaskStatus.PENDING,
        created_at=now,
        updated_at=now,
    )


def test_store_round_trips_task_record():
    store = InMemoryNetdiskRapidStore()
    record = task().__class__(
        **{
            **task().__dict__,
            "status": TaskStatus.MOVING,
            "transfer_mode": TransferMode.OPENLIST_MOVE,
            "owned_temp_resource_id": "quark-saved:task-1",
            "openlist_move_confirmed": True,
            "openlist_move_task_id": "move-1",
            "openlist_move_source_path": "/夸克网盘/tmp/Movie.mkv",
            "openlist_move_target_path": "/115网盘",
        }
    )

    store.save_task(record)

    assert store.get_task("task-1") == record
    assert store.list_tasks() == (record,)


def test_material_probe_proof_and_link_caches_use_stable_keys():
    store = InMemoryNetdiskRapidStore()

    store.save_material("source-1", 10, "mtime-1", full_sha1="A" * 40, preid="b" * 40, source_stage=SourceStage.NATIVE)
    store.save_probe_failure("quark_share", "qid", "NATIVE_PROBE_UNIMPLEMENTED")
    store.save_proof("A" * 40, 100, "bytes=1-3", "sign-val")
    store.save_link("source-1", "https://example.invalid/file", {"User-Agent": "test"})

    assert store.get_material("source-1", 10, "mtime-1")["source_stage"] == SourceStage.NATIVE
    assert store.get_material("source-1", 11, "mtime-1") is None
    assert store.get_probe_failure("quark_share", "qid") == "NATIVE_PROBE_UNIMPLEMENTED"
    assert store.get_proof("a" * 40, 100, "bytes=1-3") == "sign-val"
    link = store.get_link("source-1")
    assert link["url"] == "[REDACTED_URL]"
    assert link["url_hash"]
    assert link["host"] == "example.invalid"
