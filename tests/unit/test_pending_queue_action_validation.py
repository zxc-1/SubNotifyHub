from __future__ import annotations

from datetime import datetime, timezone

import pytest

from services.dedup.models.media import MediaFile
from services.dedup.models.pending import PendingItem
from services.dedup.stores.pending_queue import PendingQueue


def _pending_item(item_id: str = "item-1") -> PendingItem:
    return PendingItem(
        item_id=item_id,
        new_file=MediaFile(file_id="new-1", path="/media/new.mkv", name="new.mkv", size=100, quality_score=80.0),
        existing_files=[MediaFile(file_id="old-1", path="/media/old.mkv", name="old.mkv", size=90, quality_score=70.0)],
        match_type="similarity",
        similarity_score=0.91,
        status="pending",
        created_at=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
    )


@pytest.mark.asyncio
async def test_pending_queue_approve_rejects_invalid_action_without_mutating_item(tmp_path) -> None:
    queue = PendingQueue(str(tmp_path / "pending.db"))
    item = _pending_item()
    await queue.add(item)

    with pytest.raises(ValueError, match="invalid pending approve action"):
        await queue.approve(item.item_id, "drop")  # type: ignore[arg-type]

    loaded = await queue.get(item.item_id)
    assert loaded is not None
    assert loaded.status == "pending"
    assert loaded.resolved_action == ""
