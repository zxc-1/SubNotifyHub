from __future__ import annotations

import inspect
from datetime import UTC, datetime, timedelta
from typing import Any, Callable

from httpx import HTTPError

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import TemporaryResourceRecord

_NOT_FOUND_CODES = frozenset(
    {
        "QUARK_SHARE_EXPIRED",
        "NATIVE_TEMP_RESOURCE_NOT_FOUND",
        "OPENLIST_STORAGE_NOT_FOUND",
        "OPENLIST_NOT_FOUND",
        "SOURCE_LINK_NOT_FOUND",
    }
)


class NativeTempResourceCleanupService:
    """Reclaim persisted native provider resources after a restart.

    The service owns the durable claim transition. Providers only perform the
    provider-specific remote delete after a claim has been acquired.
    """

    def __init__(
        self,
        *,
        store: Any,
        provider_registry: Any,
        credential_resolver: Any,
        batch_size: int,
        fallback_adapter: Any | None = None,
        claim_lease_seconds: int = 300,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.store = store
        self.provider_registry = provider_registry
        self.credential_resolver = credential_resolver
        self.fallback_adapter = fallback_adapter
        self.batch_size = _positive_int(batch_size, default=1)
        self.claim_lease_seconds = max(60, _positive_int(claim_lease_seconds, default=300))
        self._clock = clock or (lambda: datetime.now(UTC))

    async def run_once(self, now: datetime | None = None) -> int:
        current = _utc(now or self._clock())
        due = await maybe_await(self.store.list_due_temp_resources(current, limit=self.batch_size))
        cleaned = 0
        for resource in due:
            claimed = await maybe_await(
                self.store.claim_temp_resource_cleanup(
                    resource.resource_id,
                    current,
                    current + timedelta(seconds=self.claim_lease_seconds),
                )
            )
            if claimed is None:
                continue
            try:
                provider = self._provider(claimed)
                if provider is None:
                    await self._delete_with_fallback(claimed)
                else:
                    credential = await self._credential(claimed)
                    async with credential as leased:
                        await maybe_await(provider.delete_temp_resource(claimed, leased))
            except NetdiskRapidError as exc:
                if exc.code in _NOT_FOUND_CODES:
                    await maybe_await(self.store.mark_temp_cleanup_done(claimed.resource_id, claimed.cleanup_claim_token or ""))
                    cleaned += 1
                    continue
                await self._mark_failed(claimed, exc.code)
                continue
            except (HTTPError, OSError, RuntimeError, KeyError, TypeError, ValueError):
                await self._mark_failed(claimed, "NATIVE_TEMP_RESOURCE_CLEANUP_FAILED")
                continue
            await maybe_await(self.store.mark_temp_cleanup_done(claimed.resource_id, claimed.cleanup_claim_token or ""))
            cleaned += 1
        return cleaned

    def _provider(self, resource: TemporaryResourceRecord) -> Any | None:
        getter = getattr(self.provider_registry, "get", None)
        provider = getter(resource.provider) if callable(getter) else None
        if resource.resource_type != "provider_saved_share" or provider is None:
            return None
        if not callable(getattr(provider, "delete_temp_resource", None)):
            raise NetdiskRapidError("NATIVE_PROVIDER_NOT_IMPLEMENTED", "native cleanup provider is unavailable")
        return provider

    async def _delete_with_fallback(self, resource: TemporaryResourceRecord) -> None:
        delete = getattr(self.fallback_adapter, "delete_temporary_storage", None)
        if not callable(delete):
            raise NetdiskRapidError("NATIVE_PROVIDER_NOT_IMPLEMENTED", "temporary resource cleanup provider is unavailable")
        await maybe_await(delete(resource))

    async def _credential(self, resource: TemporaryResourceRecord) -> Any:
        account_id = str(resource.account_id or "").strip()
        if not account_id or self.credential_resolver is None:
            raise NetdiskRapidError("NATIVE_CLEANUP_CREDENTIAL_UNAVAILABLE", "native temporary resource account is unavailable")

        # A rotated credential is valid for cleanup, but a record pointing to a
        # different provider or a regressed revision is corrupt and must stop.
        get_account = getattr(self.credential_resolver, "get_account", None)
        if callable(get_account):
            account = await maybe_await(get_account(account_id))
            if account is None or str(getattr(account, "provider_id", "")) != resource.provider:
                raise NetdiskRapidError("NATIVE_CLEANUP_CREDENTIAL_UNAVAILABLE", "native temporary resource account is unavailable")
            expected_revision = resource.credential_revision
            current_revision = getattr(account, "credential_revision", None)
            if expected_revision is not None and (
                not isinstance(current_revision, int) or isinstance(current_revision, bool) or current_revision < expected_revision
            ):
                raise NetdiskRapidError("NATIVE_CLEANUP_CREDENTIAL_UNAVAILABLE", "native temporary resource account is unavailable")

        from services.netdisk_connections.native_refresh import native_credential_lease, native_refresh_store

        if native_refresh_store(self.credential_resolver) is not None:
            return native_credential_lease(self.credential_resolver, account_id, refresh_allowed=False, cleanup_only=True)

        lease_factory = getattr(self.credential_resolver, "lease", None)
        if not callable(lease_factory):
            raise NetdiskRapidError("NATIVE_CLEANUP_CREDENTIAL_UNAVAILABLE", "native temporary resource account is unavailable")
        lease = lease_factory(account_id)
        if inspect.isawaitable(lease):
            lease = await lease
        if not hasattr(lease, "__aenter__") or not hasattr(lease, "__aexit__"):
            raise NetdiskRapidError("NATIVE_CLEANUP_CREDENTIAL_UNAVAILABLE", "native temporary resource account is unavailable")
        return lease

    async def _mark_failed(self, resource: TemporaryResourceRecord, code: str) -> None:
        message = (
            "native temporary resource account is unavailable"
            if code == "NATIVE_CLEANUP_CREDENTIAL_UNAVAILABLE"
            else "native temporary resource deletion failed"
        )
        await maybe_await(self.store.mark_temp_cleanup_failed(resource.resource_id, resource.cleanup_claim_token or "", message))


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _positive_int(value: object, *, default: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return default


__all__ = ["NativeTempResourceCleanupService"]
