from __future__ import annotations

import time
from dataclasses import dataclass

from .constants import PAGE_STATE_CF_HARD_CHALLENGE


@dataclass(slots=True)
class _ModeHealth:
    host: str
    mode: str
    backend_name: str | None
    fails: int = 0
    cooldown_until: float = 0.0


class ModeHealthTracker:
    def __init__(self) -> None:
        self._items: dict[tuple[str, str, str | None], _ModeHealth] = {}

    def should_skip(self, host: str, mode: str, backend_name: str | None) -> bool:
        item = self._items.get((host, mode, backend_name))
        if item is None:
            return False
        return item.cooldown_until > time.time()

    def record_result(
        self,
        *,
        host: str,
        mode: str,
        backend_name: str | None,
        ok: bool,
        threshold: int,
        cooldown_sec: int,
        failure_reason: str | None = None,
    ) -> None:
        key = (host, mode, backend_name)
        item = self._items.get(key) or _ModeHealth(host=host, mode=mode, backend_name=backend_name)
        if ok:
            item.fails = 0
            item.cooldown_until = 0.0
        else:
            if str(failure_reason or "") == PAGE_STATE_CF_HARD_CHALLENGE:
                item.fails = max(item.fails + 1, max(1, int(threshold or 1)))
            else:
                item.fails += 1
            if item.fails >= max(1, int(threshold or 1)):
                item.cooldown_until = time.time() + max(1, int(cooldown_sec or 1))
        self._items[key] = item

    def snapshot(self) -> list[dict[str, object]]:
        now = time.time()
        rows: list[dict[str, object]] = []
        for item in self._items.values():
            rows.append(
                {
                    "host": item.host,
                    "mode": item.mode,
                    "backend_name": item.backend_name,
                    "fails": item.fails,
                    "is_open": item.cooldown_until > now,
                    "cool_down_left_s": round(max(0.0, item.cooldown_until - now), 3),
                }
            )
        rows.sort(key=lambda row: (-int(row["fails"]), str(row["host"])))
        return rows
