from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from datetime import datetime
from functools import wraps
from typing import Any, AsyncIterator, ParamSpec, TypeVar

from services.netdisk_rapid.errors import NetdiskRapidError

P = ParamSpec("P")
R = TypeVar("R")


class CreationGuardMixin:
    legacy_creation_guard: Any
    store: Any

    def _initialize_creation_guard(self) -> None:
        self._creation_guard_state: ContextVar[tuple[asyncio.Task[object] | None, int, bool] | None] = ContextVar(
            "netdisk_rapid_creation_guard_state",
            default=None,
        )

    @asynccontextmanager
    async def _creation_guard(self) -> AsyncIterator[bool]:
        owner = asyncio.current_task()
        state = self._creation_guard_state.get()
        if state is not None and state[0] is owner:
            token = self._creation_guard_state.set((owner, state[1] + 1, state[2]))
            try:
                yield state[2]
            finally:
                self._creation_guard_state.reset(token)
            return

        guard = self.legacy_creation_guard
        if guard is None:
            token = self._creation_guard_state.set((owner, 1, True))
            try:
                yield True
            finally:
                self._creation_guard_state.reset(token)
            return

        context = guard() if callable(guard) else guard
        async with context as legacy_enabled:
            token = self._creation_guard_state.set((owner, 1, bool(legacy_enabled)))
            try:
                yield bool(legacy_enabled)
            finally:
                self._creation_guard_state.reset(token)

    @staticmethod
    def _require_legacy_creation(legacy_enabled: bool) -> None:
        if not legacy_enabled:
            raise NetdiskRapidError("OPENLIST_FROZEN", "legacy task creation is frozen")

    @asynccontextmanager
    async def legacy_creation_scope(self) -> AsyncIterator[None]:
        """Hold the cross-process freeze guard across legacy side effects and persistence."""

        async with self._creation_guard() as legacy_enabled:
            self._require_legacy_creation(legacy_enabled)
            yield

    def _current_creation_allows_legacy(self) -> bool:
        state = self._creation_guard_state.get()
        if state is None or state[0] is not asyncio.current_task():
            return True
        return state[2]

    def _require_record_creation_allowed(self, record: object) -> None:
        if getattr(self, "native_only", False):
            if getattr(record, "target_type", None) != "115_normal":
                raise NetdiskRapidError("TARGET_TYPE_RETIRED", "Rapid supports the 115 Cookie target")
            if _record_uses_legacy_route(record):
                raise NetdiskRapidError("OPENLIST_RETIRED", "legacy OpenList execution is retired")
        if _record_uses_legacy_route(record):
            self._require_legacy_creation(self._current_creation_allows_legacy())

    async def _record_legacy_creation(self, created_at: datetime) -> None:
        recorder = getattr(self.store, "record_legacy_creation", None)
        if callable(recorder):
            await recorder(created_at)


def creation_scope(*, require_legacy: bool) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Wrap a task/batch creation method in the cross-process policy guard."""

    def decorator(function: Callable[P, R]) -> Callable[P, R]:
        @wraps(function)
        async def wrapped(self: Any, *args: P.args, **kwargs: P.kwargs) -> R:
            async with self._creation_guard() as legacy_enabled:
                if require_legacy:
                    self._require_legacy_creation(legacy_enabled)
                return await function(self, *args, **kwargs)

        return wrapped  # type: ignore[return-value]

    return decorator


def _record_uses_legacy_route(record: object) -> bool:
    source_type = str(getattr(record, "source_type", "") or "").strip()
    if source_type not in {"provider_share_entry", "provider_share_directory"}:
        return True
    raw_mode = getattr(record, "route_mode", None)
    mode = str(getattr(raw_mode, "value", raw_mode) or "").strip()
    return mode != "native_only"


__all__ = ["CreationGuardMixin", "creation_scope"]
