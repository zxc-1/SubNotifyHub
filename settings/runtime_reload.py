from __future__ import annotations

import asyncio
from typing import Optional


class SettingsBus:
    """A tiny pub/sub helper for settings hot-reload."""

    __slots__ = ("_version", "_event")

    def __init__(self) -> None:
        self._version = 0
        self._event: Optional[asyncio.Event] = None

    def version(self) -> int:
        return int(self._version)

    def _ensure_event(self) -> Optional[asyncio.Event]:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return None
        if self._event is None:
            self._event = asyncio.Event()
        return self._event

    def publish(self) -> int:
        """Publish an update and return the new version."""

        self._version += 1
        evt = self._ensure_event()
        if evt is None:
            return int(self._version)

        try:
            evt.set()
        finally:
            self._event = asyncio.Event()
        return int(self._version)

    async def wait_for_update(self, since_version: int, *, timeout: Optional[float] = None) -> int:
        """Wait until settings version changes; returns latest version."""

        target = int(since_version)
        while self._version <= target:
            evt = self._ensure_event()
            if evt is None:
                await asyncio.sleep(0.2)
                continue
            if timeout is None:
                await evt.wait()
            else:
                await asyncio.wait_for(evt.wait(), timeout=timeout)
        return int(self._version)


_SETTINGS_BUS = SettingsBus()


def get_settings_bus() -> SettingsBus:
    """Return the process-wide settings update bus."""

    return _SETTINGS_BUS
