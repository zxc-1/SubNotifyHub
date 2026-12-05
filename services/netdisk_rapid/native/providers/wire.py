from __future__ import annotations

import asyncio
import hashlib
import inspect
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from httpx import HTTPError

from domain.netdisk_connections.models import CredentialPayload
from services.netdisk_rapid.errors import NetdiskRapidError

_REFRESH_RESPONSE_FIELDS = ("refresh_token", "expires_in", "token_type", "scope")


class RefreshCredentialTracker:
    """Keep a rotated OAuth credential pending until its encrypted store write succeeds."""

    def __init__(self) -> None:
        # A wire client is shared by all accounts for a provider.  Pending
        # rotations therefore must be keyed by the credential that triggered
        # them; a single instance-wide slot can otherwise write account B's
        # token into account A when requests overlap.
        self._pending_credential_updates: dict[str, CredentialPayload] = {}
        self._pending_credential_update: CredentialPayload | None = None
        self._last_pending_credential_key: str | None = None
        self._credential_refresh_locks: dict[str, asyncio.Lock] = {}

    def _credential_refresh_lock(self, credential: CredentialPayload | None) -> asyncio.Lock:
        key = credential_cache_key(credential)
        lock = self._credential_refresh_locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._credential_refresh_locks[key] = lock
        return lock

    def _record_refreshed_credential(
        self,
        credential: CredentialPayload | None,
        payload: Mapping[str, object],
        provider: str,
    ) -> str:
        pending = self._prepare_refreshed_credential(credential, payload, provider)
        self._remember_pending(credential, pending)
        return str(pending.values["access_token"])

    def _prepare_refreshed_credential(self, credential, payload, provider) -> CredentialPayload:
        from services.netdisk_connections.native_refresh import current_native_scope

        if current_native_scope(credential, provider_id=provider) is not None:
            if not all(isinstance(payload.get(name), str) and payload[name].strip() for name in ("access_token", "refresh_token")):
                raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", f"{provider} refresh response is incomplete")
        access_token = str(payload.get("access_token") or "").strip()
        if not access_token:
            raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", f"{provider} refresh response did not contain an access token")
        if credential is None:
            raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", f"{provider} refresh credential is unavailable")
        values = credential.as_mapping()
        values["access_token"] = access_token
        for field_name in _REFRESH_RESPONSE_FIELDS:
            value = payload.get(field_name)
            if value is None or value == "":
                continue
            if isinstance(value, (str, int, float, bool)):
                values[field_name] = value
        return CredentialPayload(
            values=values,
            principal_key=credential.principal_key,
            schema_version=credential.schema_version,
        )

    def _remember_pending(self, credential, pending):
        key = credential_cache_key(credential)
        self._pending_credential_updates[key] = pending
        # Keep the historical attribute for injected clients that inspect it
        # directly, while all runtime reads use the keyed mapping below.
        self._pending_credential_update = pending
        self._last_pending_credential_key = key

    async def _verify_refreshed_credential(self, credential):
        from integrations.netdisk_connections.providers.aliyun import AliyunAuthProvider
        from integrations.netdisk_connections.providers.pikpak import PikPakAuthProvider
        from integrations.netdisk_connections.providers.thunder import ThunderAuthProvider

        providers = {"aliyun": AliyunAuthProvider, "pikpak": PikPakAuthProvider, "thunder": ThunderAuthProvider}
        provider = providers.get(self.provider_name)
        if provider is None:
            raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", "native identity verification is unavailable")
        return await provider(client=self.transport).health(credential)

    def _cache_verified(self, original, refreshed):
        cache = self._access_token_cache
        access = str(refreshed.values["access_token"])
        cache[credential_cache_key(original)] = access
        cache[credential_cache_key(refreshed)] = access
        return access

    async def recover_native_credential(self, scope):
        if scope.provider_id != self.provider_name:
            raise NetdiskRapidError("NATIVE_ACCOUNT_UNAVAILABLE", "native account belongs to another provider")
        original = scope.credential
        refreshed = await scope.recover(self._verify_refreshed_credential)
        if refreshed is not None:
            self._cache_verified(original, refreshed)

    async def _refresh_access_token(self, credential, exchange):
        from services.netdisk_connections.native_refresh import current_native_scope

        scope = current_native_scope(credential, provider_id=self.provider_name)
        if scope is None and current_native_scope(credential) is not None:
            raise NetdiskRapidError("NATIVE_ACCOUNT_UNAVAILABLE", "native account belongs to another provider")
        if scope is None:
            pending = await exchange()
            self._remember_pending(credential, pending)
            return str(pending.values["access_token"])
        refreshed = await scope.refresh(exchange, self._verify_refreshed_credential)
        return self._cache_verified(credential, refreshed)

    def pending_credential_update(self, credential: CredentialPayload | None = None) -> CredentialPayload | None:
        if credential is not None:
            return self._pending_credential_updates.get(credential_cache_key(credential))
        if self._last_pending_credential_key is not None:
            pending = self._pending_credential_updates.get(self._last_pending_credential_key)
            if pending is not None:
                return pending
        if len(self._pending_credential_updates) == 1:
            return next(iter(self._pending_credential_updates.values()))
        return self._pending_credential_update

    def confirm_credential_update(self, credential: CredentialPayload) -> None:
        for key, pending in tuple(self._pending_credential_updates.items()):
            if pending is credential:
                self._pending_credential_updates.pop(key, None)
                break
        if self._pending_credential_update is credential:
            self._pending_credential_update = next(reversed(self._pending_credential_updates.values()), None)
            self._last_pending_credential_key = next(reversed(self._pending_credential_updates), None)


async def maybe_await(value: Any) -> Any:
    return await value if inspect.isawaitable(value) else value


async def request_json(
    transport: Any,
    method_name: str,
    url: str,
    *,
    headers: Mapping[str, str] | None = None,
    params: Mapping[str, object] | None = None,
    data: Mapping[str, object] | None = None,
    json: Mapping[str, object] | None = None,
    provider: str,
    allow_status: set[int] | None = None,
    invalid_refresh_code: str | None = None,
    credential: CredentialPayload | None = None,
    cleanup: bool = False,
) -> object:
    from services.netdisk_connections.native_refresh import current_native_scope

    scope = current_native_scope(credential, provider_id=provider) if credential is not None else None
    if credential is not None and scope is None and current_native_scope(provider_id=provider) is not None:
        raise NetdiskRapidError("NATIVE_CREDENTIAL_REFRESH_OWNER_MISSING", "native request credential has no active account lease")
    if scope is not None:
        await scope.validate(cleanup=cleanup)
    method = getattr(transport, method_name.lower(), None)
    if not url or not callable(method):
        raise NetdiskRapidError("NATIVE_PROVIDER_UNAVAILABLE", f"{provider} HTTP transport is unavailable")
    kwargs: dict[str, object] = {"headers": dict(headers or {}), "follow_redirects": False}
    if params is not None:
        kwargs["params"] = dict(params)
    if data is not None:
        kwargs["data"] = dict(data)
    if json is not None:
        kwargs["json"] = dict(json)
    try:
        response = await maybe_await(method(url, **kwargs))
    except NetdiskRapidError:
        raise
    except (HTTPError, OSError, RuntimeError, KeyError, TypeError, ValueError) as exc:
        raise NetdiskRapidError("NATIVE_PROVIDER_UNAVAILABLE", f"{provider} request failed") from exc
    if invalid_refresh_code is not None and getattr(response, "status_code", None) == 400:
        try:
            error = await _parse_response_json(response, provider)
        except NetdiskRapidError:
            error = None
        if isinstance(error, Mapping) and error.get("code") == invalid_refresh_code:
            raise NetdiskRapidError("NATIVE_AUTH_REQUIRED", f"{provider} refresh token was rejected. Reconnect the source account.")
    _validate_response_status(response, provider, allow_status)
    return await _parse_response_json(response, provider)


def _validate_response_status(response: Any, provider: str, allow_status: set[int] | None) -> None:
    status = getattr(response, "status_code", 200)
    if not isinstance(status, int) or isinstance(status, bool):
        raise NetdiskRapidError("NATIVE_PROVIDER_UNAVAILABLE", f"{provider} returned an invalid HTTP status")
    if status >= 400 and status not in (allow_status or set()):
        if status in {401, 403}:
            code = "NATIVE_AUTH_REQUIRED"
        elif status == 429:
            code = "NATIVE_PROVIDER_RATE_LIMITED"
        elif status >= 500:
            code = "NATIVE_PROVIDER_UPSTREAM_FAILED"
        else:
            code = "NATIVE_PROVIDER_UNAVAILABLE"
        raise NetdiskRapidError(code, f"{provider} request was rejected")


async def _parse_response_json(response: Any, provider: str) -> object:
    parser = getattr(response, "json", None)
    try:
        value = parser() if callable(parser) else response
        return await maybe_await(value)
    except (NetdiskRapidError, HTTPError, OSError, RuntimeError, KeyError, TypeError, ValueError) as exc:
        raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", f"{provider} returned invalid JSON") from exc


def require_mapping(value: object, provider: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", f"{provider} response is invalid")
    return value


def require_success_code(value: object, provider: str, *, code_keys: tuple[str, ...] = ("code",)) -> Mapping[str, object]:
    payload = require_mapping(value, provider)
    code: object = None
    for key in code_keys:
        if key in payload:
            code = payload[key]
            break
    if code not in (None, 0, "0", 200, "200", "OK", "ok", True):
        raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", f"{provider} response rejected")
    return payload


def nested_data(value: Mapping[str, object], provider: str) -> Mapping[str, object]:
    data = value.get("data")
    return data if isinstance(data, Mapping) else value


def credential_values(credential: Any | None) -> Mapping[str, object]:
    values = getattr(credential, "values", {}) if credential is not None else {}
    return values if isinstance(values, Mapping) else {}


def credential_cache_key(credential: Any | None) -> str:
    """Return a stable, non-secret identifier for an in-memory credential cache."""

    values = credential_values(credential)
    material = "\x00".join(f"{key}={values[key]}" for key in sorted(values, key=str))
    if not material:
        return "anonymous"
    return hashlib.sha256(material.encode("utf-8", "backslashreplace")).hexdigest()


def bearer_headers(credential: Any | None, *, user_agent: str = "SubNotifyHub/2") -> dict[str, str]:
    values = credential_values(credential)
    headers = {"Accept": "application/json", "User-Agent": user_agent}
    token = str(values.get("access_token") or values.get("token") or "").strip()
    cookie = str(values.get("cookie") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if cookie:
        headers["Cookie"] = cookie
    return headers


async def find_entry(
    list_page: Callable[[str, str | None], Awaitable[Mapping[str, object]]],
    entry_ref: str,
    provider: str,
    *,
    root_ref: str = "0",
) -> Mapping[str, object] | None:
    """Walk provider pages until a source entry is found.

    Native shares expose different cursor shapes, but every wire client
    normalizes them to ``items``/``next_cursor``.  Walking here prevents a
    nested file from silently becoming synthetic ``size=0`` metadata.
    """

    queue = [root_ref]
    visited: set[str] = set()
    while queue:
        parent = queue.pop(0)
        if parent in visited:
            continue
        visited.add(parent)
        cursor: str | None = None
        seen_cursors: set[str] = set()
        while True:
            page = require_mapping(await list_page(parent, cursor), provider)
            items = page.get("items")
            if not isinstance(items, (list, tuple)):
                raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", f"{provider} file list is invalid")
            for item in items:
                if not isinstance(item, Mapping):
                    raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", f"{provider} file entry is invalid")
                item_id = str(item.get("id") or "").strip()
                if item_id == entry_ref:
                    return item
                if item_id and bool(item.get("is_dir")):
                    list_ref = str(item.get("list_ref") or item_id).strip()
                    if list_ref:
                        queue.append(list_ref)
            next_cursor = str(page.get("next_cursor") or "").strip() or None
            if next_cursor is None:
                break
            if next_cursor in seen_cursors:
                raise NetdiskRapidError("NATIVE_PROVIDER_RESPONSE_INVALID", f"{provider} listing cursor repeated")
            seen_cursors.add(next_cursor)
            cursor = next_cursor
    return None


__all__ = [
    "RefreshCredentialTracker",
    "bearer_headers",
    "credential_cache_key",
    "credential_values",
    "find_entry",
    "maybe_await",
    "nested_data",
    "request_json",
    "require_mapping",
    "require_success_code",
]
