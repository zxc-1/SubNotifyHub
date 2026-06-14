from __future__ import annotations

import time
from dataclasses import replace

from .models import PageRequest, PageSnapshot


class SnapshotCache:
    def __init__(self) -> None:
        self._items: dict[tuple[str, str, str, str], tuple[float, PageSnapshot]] = {}

    @staticmethod
    def _key(request: PageRequest, *, scope: str) -> tuple[str, str, str, str]:
        requested_mode = request.force_mode or "auto"
        if scope == "public":
            return (scope, request.source, request.url, requested_mode)
        return (scope, request.source, request.session_key or request.url, requested_mode)

    def get(self, request: PageRequest, *, scope: str) -> PageSnapshot | None:
        item = self._items.get(self._key(request, scope=scope))
        if item is None:
            return None
        expires_at, snapshot = item
        if expires_at <= time.time():
            self._items.pop(self._key(request, scope=scope), None)
            return None
        return replace(snapshot, metadata=dict(snapshot.metadata), errors=list(snapshot.errors))

    def set(self, request: PageRequest, snapshot: PageSnapshot, *, ttl_sec: int, scope: str) -> None:
        if ttl_sec <= 0:
            return
        self._items[self._key(request, scope=scope)] = (
            time.time() + int(ttl_sec),
            replace(snapshot, metadata=dict(snapshot.metadata), errors=list(snapshot.errors)),
        )

    def clear(self) -> None:
        self._items.clear()
