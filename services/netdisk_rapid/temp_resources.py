from __future__ import annotations

from dataclasses import replace
from datetime import datetime

from services.netdisk_rapid.models import TemporaryResourceRecord


class InMemoryTemporaryResourceRegistry:
    def __init__(self) -> None:
        self._items: dict[str, TemporaryResourceRecord] = {}

    def register(self, record: TemporaryResourceRecord) -> None:
        self._items[record.resource_id] = record

    def get(self, resource_id: str) -> TemporaryResourceRecord | None:
        return self._items.get(resource_id)

    def due_for_cleanup(self, now: datetime) -> list[TemporaryResourceRecord]:
        return [record for record in self._items.values() if record.cleanup_status == "pending" and record.expires_at <= now]

    def mark_done(self, resource_id: str) -> None:
        self._items[resource_id] = replace(self._items[resource_id], cleanup_status="done")

    def mark_failed(self, resource_id: str) -> None:
        self._items[resource_id] = replace(self._items[resource_id], cleanup_status="failed")
