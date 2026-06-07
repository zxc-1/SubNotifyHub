from __future__ import annotations

import asyncio
import weakref
from typing import Optional


class SettingsBus:
    """A tiny pub/sub helper for settings hot-reload."""

    __slots__ = ("_version", "_events")

    def __init__(self) -> None:
        self._version = 0
        self._events: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Event]" = weakref.WeakKeyDictionary()

    def version(self) -> int:
        return int(self._version)

    def _ensure_event(self) -> Optional[asyncio.Event]:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return None
        evt = self._events.get(loop)
        if evt is None:
            evt = asyncio.Event()
            self._events[loop] = evt
        return evt

    def publish(self) -> int:
        """Publish an update and return the new version."""

        self._version += 1
        try:
            current_loop = asyncio.get_running_loop()
        except RuntimeError:
            current_loop = None

        for loop, evt in list(self._events.items()):
            if loop.is_closed():
                self._events.pop(loop, None)
                continue
            if loop is current_loop:
                evt.set()
            else:
                loop.call_soon_threadsafe(evt.set)
            self._events.pop(loop, None)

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
