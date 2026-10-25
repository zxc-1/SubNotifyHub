"""Durable native refreshes share the account lock and health recovery envelope."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from httpx import HTTPError

from domain.netdisk_connections.enums import AccountStatus
from domain.netdisk_connections.models import CredentialPayload, HealthResult
from services.netdisk_rapid.errors import NetdiskRapidError

_SCOPES: ContextVar[tuple[NativeCredentialScope, ...]] = ContextVar("native_credential_scopes", default=())


def native_refresh_store(resolver):
    store = getattr(resolver, "store", None) or resolver
    required = (
        "health_lease",
        "begin_health_refresh",
        "save_health_refresh_checkpoint",
        "finish_health_refresh",
        "release_health_refresh",
        "has_native_refresh",
    )
    return store if all(callable(getattr(store, name, None)) for name in required) else None


def _store_error(exc):
    code = getattr(exc, "code", None)
    if code in {"CREDENTIAL_REVISION_CONFLICT", "HEALTH_REFRESH_OUTCOME_UNKNOWN"}:
        return NetdiskRapidError("NATIVE_CREDENTIAL_REFRESH_CONFLICT", "account refresh is in progress or requires recovery")
    if code == "ACCOUNT_PRINCIPAL_MISMATCH":
        return NetdiskRapidError(code, "account identity does not match")
    if code in {"ACCOUNT_NOT_FOUND", "ACCOUNT_NOT_CONNECTED"}:
        return NetdiskRapidError("NATIVE_ACCOUNT_UNAVAILABLE", "native account is unavailable")
    return NetdiskRapidError("NATIVE_CREDENTIAL_REFRESH_PERSIST_FAILED", "native refresh could not be persisted")


async def _store_call(operation):
    try:
        return await operation
    except (NetdiskRapidError, HTTPError, OSError, RuntimeError, KeyError, TypeError, ValueError) as exc:
        raise _store_error(exc) from None


async def _complete_store_call(operation):
    task = asyncio.create_task(_store_call(operation))
    cancellation = None
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError as exc:
            cancellation = exc
    result = task.result()
    if cancellation is not None:
        raise cancellation
    return result


@dataclass(slots=True, repr=False)
class NativeCredentialScope:
    store: Any
    account_id: str
    provider_id: str
    revision: int
    credential: CredentialPayload
    owner: Any
    active: bool = True
    aliases: list[CredentialPayload] = field(default_factory=list)
    refresh_allowed: bool = True
    cleanup_only: bool = False

    def _require_owner(self):
        if not self.active or self.owner is not asyncio.current_task() or not any(scope is self for scope in _SCOPES.get()):
            raise NetdiskRapidError("NATIVE_CREDENTIAL_REFRESH_CONFLICT", "native account lease is no longer active in this task")

    async def validate(self, *, cleanup=False):
        self._require_owner()
        if self.cleanup_only and not cleanup:
            raise NetdiskRapidError("NATIVE_CREDENTIAL_REFRESH_CONFLICT", "cleanup credential cannot be used for native business")
        account = await _store_call(self.store.get_account(self.account_id))
        if account is None or account.status is AccountStatus.REVOKED or (account.status is AccountStatus.DISABLED and not cleanup):
            raise NetdiskRapidError("NATIVE_ACCOUNT_UNAVAILABLE", "native account is unavailable")
        if account.provider_id != self.provider_id or account.credential_revision != self.revision:
            raise NetdiskRapidError("NATIVE_CREDENTIAL_REFRESH_CONFLICT", "native account changed during use")
        if getattr(account, "last_health_code", None) == "ACCOUNT_PRINCIPAL_MISMATCH":
            raise NetdiskRapidError("ACCOUNT_PRINCIPAL_MISMATCH", "native account identity requires reauthorization")
        principal = self.credential.principal_key
        if not isinstance(principal, str) or not principal.strip():
            raise NetdiskRapidError("ACCOUNT_PRINCIPAL_MISMATCH", "native account requires a verified identity; reconnect the account")

    async def pending(self):
        self._require_owner()
        pending = await _store_call(self.store.has_health_refresh(self.account_id, self.revision))
        if pending and (not self.refresh_allowed or not await _store_call(self.store.has_native_refresh(self.account_id, self.revision))):
            raise NetdiskRapidError("NATIVE_CREDENTIAL_REFRESH_CONFLICT", "account health or authorization recovery must finish before native use")
        return pending

    async def recover(self, verify):
        await self.validate()
        if not await self.pending():
            return None
        return await self.refresh(None, verify)

    async def refresh(self, exchange, verify):
        self._require_owner()
        if not self.refresh_allowed:
            raise NetdiskRapidError("NATIVE_CREDENTIAL_REFRESH_CONFLICT", "shared native credential cannot be refreshed")
        await self.validate()
        await self.pending()
        lease = await _store_call(self.store.begin_health_refresh(self.account_id, self.revision, origin="native"))
        try:
            refreshed = lease.credential
            if refreshed is None:
                if exchange is None:
                    raise NetdiskRapidError("NATIVE_CREDENTIAL_REFRESH_CONFLICT", "native refresh response is unavailable")
                refreshed = await exchange()
                await _complete_store_call(self.store.save_health_refresh_checkpoint(lease, refreshed))
            result = await verify(refreshed)
            if not isinstance(result, HealthResult) or not result.healthy:
                code = (
                    "ACCOUNT_PRINCIPAL_MISMATCH" if isinstance(result, HealthResult) and result.code == "ACCOUNT_PRINCIPAL_MISMATCH" else "NATIVE_AUTH_REQUIRED"
                )
                raise NetdiskRapidError(code, "refreshed native credential could not be verified")
            safe_result = HealthResult(True, "OK", "native account identity verified", checked_at=result.checked_at)
            await _complete_store_call(self.store.finish_health_refresh(lease, safe_result))
            self.aliases.append(self.credential)
            self.credential = refreshed
            self.revision += 1
        finally:
            await _complete_store_call(self.store.release_health_refresh(lease))
        # Metadata changes are independent of the credential file lock. A
        # disable/rebind during release must be visible before using the token.
        await self.validate()
        return refreshed


def current_native_scope(credential=None, *, provider_id=None, account_id=None, store=None):
    matches = []
    for scope in reversed(_SCOPES.get()):
        if not scope.active or scope.owner is not asyncio.current_task():
            continue
        if account_id is not None and scope.account_id != account_id:
            continue
        if provider_id is not None and scope.provider_id != provider_id:
            continue
        if store is not None and scope.store.db_path.resolve() != store.db_path.resolve():
            continue
        if credential is None or credential is scope.credential or any(credential is alias for alias in scope.aliases):
            return scope
        if credential != scope.credential and credential not in scope.aliases:
            continue
        matches.append(scope)
    if len(matches) > 1:
        raise NetdiskRapidError("NATIVE_CREDENTIAL_REFRESH_OWNER_MISSING", "equal credentials require an explicit account owner")
    return matches[0] if matches else None


@asynccontextmanager
async def _registered_scope(scope):
    token = _SCOPES.set((*_SCOPES.get(), scope))
    try:
        await scope.validate(cleanup=scope.cleanup_only)
        await scope.pending()
        yield scope
    finally:
        scope.active = False
        _SCOPES.reset(token)


@asynccontextmanager
async def native_credential_scope(resolver, account_id, *, expected_revision=None, explicit=None, refresh_allowed=True, cleanup_only=False):
    if cleanup_only and refresh_allowed:
        raise NetdiskRapidError("NATIVE_CREDENTIAL_REFRESH_CONFLICT", "cleanup must use a shared credential lease")
    store = native_refresh_store(resolver)
    if store is None:
        raise NetdiskRapidError("NATIVE_CREDENTIAL_REFRESH_PERSIST_FAILED", "native refresh store is unavailable")
    existing = current_native_scope(explicit, account_id=account_id, store=store)
    if existing is not None:
        if (refresh_allowed and not existing.refresh_allowed) or (existing.cleanup_only and not cleanup_only):
            raise NetdiskRapidError("NATIVE_CREDENTIAL_REFRESH_CONFLICT", "native credential lease cannot be upgraded")
        await existing.validate(cleanup=cleanup_only)
        if cleanup_only and not existing.cleanup_only:
            restricted = NativeCredentialScope(
                store,
                account_id,
                existing.provider_id,
                existing.revision,
                existing.credential,
                asyncio.current_task(),
                refresh_allowed=False,
                cleanup_only=True,
            )
            async with _registered_scope(restricted):
                yield restricted
        else:
            yield existing
        return
    account = await _store_call(store.get_account(account_id))
    if account is None:
        raise NetdiskRapidError("NATIVE_ACCOUNT_UNAVAILABLE", "native account is unavailable")
    revision = account.credential_revision if expected_revision is None else expected_revision
    context = (
        store.health_lease(account_id, expected_revision=revision) if refresh_allowed else store.lease_for_revision(account_id, expected_revision=revision)
    )
    try:
        credential = await context.__aenter__()
    except (NetdiskRapidError, HTTPError, OSError, RuntimeError, KeyError, TypeError, ValueError) as exc:
        raise _store_error(exc) from None
    scope = NativeCredentialScope(
        store,
        account_id,
        account.provider_id,
        revision,
        credential,
        asyncio.current_task(),
        refresh_allowed=refresh_allowed,
        cleanup_only=cleanup_only,
    )
    try:
        if explicit is not None and explicit != credential:
            raise NetdiskRapidError("NATIVE_CREDENTIAL_REFRESH_CONFLICT", "explicit credential no longer belongs to this account revision")
        async with _registered_scope(scope):
            yield scope
    finally:
        await context.__aexit__(None, None, None)


@asynccontextmanager
async def native_credential_lease(resolver, account_id, *, expected_revision=None, refresh_allowed=True, cleanup_only=False):
    async with native_credential_scope(
        resolver,
        account_id,
        expected_revision=expected_revision,
        refresh_allowed=refresh_allowed,
        cleanup_only=cleanup_only,
    ) as scope:
        yield scope.credential
