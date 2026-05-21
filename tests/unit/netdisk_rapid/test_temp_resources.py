from datetime import UTC, datetime, timedelta

from services.netdisk_rapid.models import TemporaryResourceRecord
from services.netdisk_rapid.temp_resources import InMemoryTemporaryResourceRegistry


def test_temp_registry_tracks_due_cleanup_and_marks_done_or_failed():
    now = datetime.now(UTC)
    registry = InMemoryTemporaryResourceRegistry()
    record = TemporaryResourceRecord(
        resource_id="tmp-1",
        resource_type="openlist_storage",
        provider="quark_share",
        mount_path="/tmp/quark",
        file_id=None,
        source_identity="quark_share:qid",
        expires_at=now - timedelta(seconds=1),
        cleanup_status="pending",
    )

    registry.register(record)

    assert registry.due_for_cleanup(now) == [record]
    registry.mark_done("tmp-1")
    assert registry.get("tmp-1").cleanup_status == "done"
    registry.mark_failed("tmp-1")
    assert registry.get("tmp-1").cleanup_status == "failed"
