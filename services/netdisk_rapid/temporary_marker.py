from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime


@dataclass(frozen=True)
class TemporaryMark:
    kind: str
    provider: str
    file_id: str
    expires_at: datetime


class InMemoryTemporaryMarker:
    def __init__(self) -> None:
        self._marks: dict[tuple[str, str, str], TemporaryMark] = {}

    async def mark(self, kind: str, provider: str, file_id: str, expires_at: datetime) -> TemporaryMark:
        record = TemporaryMark(kind, provider, file_id, expires_at)
        self._marks[(kind, provider, file_id)] = record
        return record

    async def is_marked(self, kind: str, provider: str, file_id: str, now: datetime | None = None) -> bool:
        now = now or datetime.now(UTC)
        key = (kind, provider, file_id)
        record = self._marks.get(key)
        if record is None:
            return False
        if record.expires_at <= now:
            self._marks.pop(key, None)
            return False
        return True
