from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError

_NOT_FOUND_CODES = {"OPENLIST_STORAGE_NOT_FOUND", "OPENLIST_NOT_FOUND", "SOURCE_LINK_NOT_FOUND"}


class ManagedSourceCleaner:
    def __init__(self, *, store: Any, cleanup_adapter: Any) -> None:
        self._store = store
        self._cleanup_adapter = cleanup_adapter

    async def cleanup(self, resolved: Any, task_id: str) -> None:
        resource_id = getattr(resolved, "resource_id", None)
        if not resource_id:
            return
        release_error: Exception | None = None
        release = getattr(resolved, "release", None)
        if release is not None:
            try:
                await maybe_await(release())
            except Exception as exc:
                release_error = exc
        await maybe_await(self._store.release_temp_resource_owner(resource_id, task_id))
        if await maybe_await(self._store.has_active_temp_resource_owners(resource_id, datetime.now(UTC))):
            if release_error is not None:
                await self._mark_failed(resource_id, release_error)
            return
        resource = await maybe_await(self._store.get_temp_resource(resource_id))
        if resource is None or resource.cleanup_status == "done":
            return
        try:
            await maybe_await(self._cleanup_adapter.delete_temporary_storage(resource))
        except NetdiskRapidError as exc:
            if exc.code in _NOT_FOUND_CODES:
                await maybe_await(self._store.mark_temp_cleanup_done(resource_id))
                return
            await self._mark_failed(resource_id, exc)
        except (AttributeError, OSError, RuntimeError, TypeError, ValueError) as exc:
            await self._mark_failed(resource_id, exc)
        else:
            await maybe_await(self._store.mark_temp_cleanup_done(resource_id))

    async def _mark_failed(self, resource_id: str, error: Exception) -> None:
        await maybe_await(self._store.mark_temp_cleanup_failed(resource_id, str(error)))
