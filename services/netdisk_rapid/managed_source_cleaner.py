from __future__ import annotations

from datetime import UTC, datetime, timedelta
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
        lifecycle_version = _lifecycle_version(resolved)
        now = datetime.now(UTC)
        resource = await maybe_await(
            self._store.release_and_claim_temp_resource_cleanup(
                resource_id,
                task_id,
                now,
                now + timedelta(minutes=5),
                lifecycle_version,
            )
        )
        if resource is None:
            return
        claim_token = resource.cleanup_claim_token
        if claim_token is None:
            return
        release = getattr(resolved, "release", None)
        if release is not None:
            try:
                await maybe_await(release())
            except Exception as exc:
                await self._mark_failed(resource_id, claim_token, exc)
                return
        try:
            await maybe_await(self._cleanup_adapter.delete_temporary_storage(resource))
        except NetdiskRapidError as exc:
            if exc.code in _NOT_FOUND_CODES:
                await maybe_await(self._store.mark_temp_cleanup_done(resource_id, claim_token))
                return
            await self._mark_failed(resource_id, claim_token, exc)
        except (AttributeError, OSError, RuntimeError, TypeError, ValueError) as exc:
            await self._mark_failed(resource_id, claim_token, exc)
        else:
            await maybe_await(self._store.mark_temp_cleanup_done(resource_id, claim_token))

    async def release(self, resolved: Any, task_id: str) -> None:
        resource_id = getattr(resolved, "resource_id", None)
        if not resource_id:
            return
        await self.release_resource(resource_id, task_id, _lifecycle_version(resolved))

    async def release_resource(self, resource_id: str, task_id: str, lifecycle_version: int) -> None:
        await maybe_await(self._store.release_temp_resource_owner(resource_id, task_id, lifecycle_version))

    async def _mark_failed(self, resource_id: str, claim_token: str, error: Exception) -> None:
        await maybe_await(self._store.mark_temp_cleanup_failed(resource_id, claim_token, str(error)))


def _lifecycle_version(value: Any) -> int:
    version = getattr(value, "lifecycle_version", None)
    if version is None:
        return 0
    if not isinstance(version, int) or isinstance(version, bool) or version < 0:
        raise ValueError("managed resource lifecycle version is invalid")
    return version
