from __future__ import annotations

import hashlib
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from domain.netdisk_connections.enums import AuthMethod, AuthSessionStatus
from domain.netdisk_connections.models import (
    AuthChallenge,
    AuthMethodDescriptor,
    AuthPollResult,
    AuthSessionRecord,
    AuthStartRequest,
    CredentialFieldDescriptor,
    CredentialPayload,
    HealthResult,
)
from ports.netdisk_connections import ProviderAuthError

from .base import ProviderAuthMixin
from .http import maybe_await, request_json, status_error


def _text(value: object) -> str:
    return str(value or "").strip()


def _truthy(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return value != 0
    return _text(value).casefold() in {"1", "true", "yes", "y", "on", "authorized", "success", "ok", "complete", "completed"}


def _success_code(value: object) -> bool:
    if isinstance(value, bool):
        return value
    return value in {0, "0", 1, "1", 200, "200", "ok", "OK", "success", "SUCCESS"}


def _wire_success(value: object) -> bool:
    """Interpret provider success markers without Python's bool/int aliasing."""

    if value is None:
        return True
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value in {0, 200}
    return _text(value).casefold() in {"0", "200", "ok", "success", "completed", "complete"}


def _wire_error_code(value: object) -> str:
    """Map a provider JSON status marker to a stable auth error code."""

    if isinstance(value, bool):
        return "" if value else "AUTH_PROVIDER_UNAUTHORIZED"
    try:
        numeric = int(_text(value))
    except (TypeError, ValueError):
        numeric = None
    if numeric == 429:
        return "AUTH_PROVIDER_RATE_LIMITED"
    if numeric is not None and numeric >= 500:
        return "AUTH_PROVIDER_UPSTREAM_FAILED"
    if numeric in {401, 403}:
        return "AUTH_PROVIDER_UNAUTHORIZED"
    return "AUTH_PROVIDER_UNAUTHORIZED"


def _token_envelope_error(raw: Mapping[str, object], *, depth: int = 0) -> str | None:
    """Find explicit error markers in common token response envelopes."""

    if depth > 3:
        return None
    for key in ("error", "error_code", "errorCode"):
        value = raw.get(key)
        if isinstance(value, Mapping):
            nested = _token_envelope_error(value, depth=depth + 1)
            return nested or "AUTH_PROVIDER_UNAUTHORIZED"
        if value not in (None, "", False):
            return _wire_error_code(value) if key != "error" or not isinstance(value, str) else "AUTH_PROVIDER_UNAUTHORIZED"
    if error := _token_status_error(raw):
        return error
    for key in ("data", "result", "payload"):
        nested = raw.get(key)
        if isinstance(nested, Mapping):
            error = _token_envelope_error(nested, depth=depth + 1)
            if error:
                return error
    return None


def _token_status_error(raw: Mapping[str, object]) -> str | None:
    for key in ("status", "state", "code", "errno", "res_code"):
        if key in raw and not _wire_success(raw.get(key)):
            return _wire_error_code(raw.get(key))
    for key in ("success", "ok"):
        if key in raw and not _truthy(raw.get(key)):
            return "AUTH_PROVIDER_UNAUTHORIZED"
    return None


def _health_marker_error(key: str, value: object, *, depth: int) -> str | None:
    if isinstance(value, Mapping):
        return _health_envelope_error(value, depth=depth + 1) or "AUTH_PROVIDER_UNAVAILABLE"
    if key in {"error", "error_code", "errorCode"} and value in (None, "", False):
        return None
    if _truthy(value) if key in {"success", "ok", "healthy"} else _wire_success(value):
        return None
    marker = _text(value).casefold().replace("_", "").replace("-", "")
    if marker in {
        "401",
        "403",
        "unauthorized",
        "unauthenticated",
        "invalidtoken",
        "accesstokeninvalid",
        "invalidaccesstoken",
        "accesstokenexpired",
        "tokenexpired",
    }:
        return "AUTH_PROVIDER_UNAUTHORIZED"
    if marker == "429":
        return "AUTH_PROVIDER_RATE_LIMITED"
    if marker.isascii() and marker.isdigit() and 500 <= int(marker) < 600:
        return "AUTH_PROVIDER_UPSTREAM_FAILED"
    return "AUTH_PROVIDER_UNAVAILABLE"


def _health_envelope_error(raw: Mapping[str, object], *, depth: int = 0) -> str | None:
    """Keep ambiguous probe failures from authorizing a credential exchange."""
    if depth > 3:
        return "AUTH_PROVIDER_UNAVAILABLE"
    errors = []
    for key in ("error", "error_code", "errorCode", "status", "state", "code", "errno", "res_code", "success", "ok", "healthy"):
        if key not in raw:
            continue
        if error := _health_marker_error(key, raw[key], depth=depth):
            errors.append(error)
    for key in ("data", "result", "payload"):
        nested = raw.get(key)
        if isinstance(nested, Mapping) and (error := _health_envelope_error(nested, depth=depth + 1)):
            errors.append(error)
    # A rate limit or upstream failure must win over a generic failure marker.
    for code in ("AUTH_PROVIDER_RATE_LIMITED", "AUTH_PROVIDER_UPSTREAM_FAILED", "AUTH_PROVIDER_UNAUTHORIZED", "AUTH_PROVIDER_UNAVAILABLE"):
        if code in errors:
            return code
    return None


def _poll_error_code(status: object, code: object) -> str | None:
    normalized_status = _text(status).casefold()
    normalized_code = _text(code).casefold()
    if normalized_status in {"expired", "timeout", "timed_out"}:
        return "AUTH_SESSION_EXPIRED"
    if normalized_status in {"failed", "error", "denied", "rejected", "unauthorized", "cancelled", "canceled"}:
        return "AUTH_PROVIDER_UNAUTHORIZED"
    if normalized_status in {"401", "403"} or normalized_code in {"401", "403", "unauthorized", "invalid_token"}:
        return "AUTH_PROVIDER_UNAUTHORIZED"
    if normalized_status == "429" or normalized_code == "429":
        return "AUTH_PROVIDER_RATE_LIMITED"
    try:
        numeric_status = int(normalized_status)
    except (TypeError, ValueError):
        numeric_status = None
    try:
        numeric_code = int(normalized_code)
    except (TypeError, ValueError):
        numeric_code = None
    if (numeric_status is not None and numeric_status >= 500) or (numeric_code is not None and numeric_code >= 500):
        return "AUTH_PROVIDER_UPSTREAM_FAILED"
    return None


def _canonical_credential_key(value: object) -> str:
    key = _text(value)
    aliases = {
        "accessToken": "access_token",
        "refreshToken": "refresh_token",
        "clientId": "client_id",
        "clientSecret": "client_secret",
        "deviceId": "device_id",
        "expiresIn": "expires_in",
        "tokenType": "token_type",
        "userId": "user_id",
        "accountId": "account_id",
        "principalKey": "principal_key",
    }
    return aliases.get(key, key)


class GenericHttpAuthProvider(ProviderAuthMixin):
    """Common auth adapter for providers with an injected official client.

    The client may expose a semantic ``health(values)`` method (used by the
    deterministic contract tests and by provider SDK integrations), or a
    regular async HTTP ``get``/``post`` client.  Credentials only cross this
    boundary in encrypted session/account payloads; challenge metadata never
    contains credential material.
    """

    provider_id = ""
    display_name = "网盘"
    principal_hint = "网盘账号"
    auth_method = AuthMethod.MANUAL_TOKEN
    credential_fields: tuple[CredentialFieldDescriptor, ...] = ()
    method_descriptors: tuple[AuthMethodDescriptor, ...] | None = None
    health_url = ""
    health_http_method = "get"
    start_url = ""
    token_url = ""
    token_method = "post"
    client_id_default = ""
    client_secret_default = ""
    verified_capabilities: Mapping[str, bool] = {"account_connection": True}

    def __init__(self, *, client: Any | None = None, client_factory: Any | None = None, clock: Any | None = None) -> None:
        self.client = client
        self.client_factory = client_factory
        self.clock = clock or (lambda: datetime.now(UTC))

    def methods(self) -> tuple[AuthMethodDescriptor, ...]:
        if self.method_descriptors is not None:
            return self.method_descriptors
        return (AuthMethodDescriptor(self.auth_method, "secret_form", self.credential_fields),)

    def _descriptor_for(self, method: AuthMethod) -> AuthMethodDescriptor | None:
        return next((descriptor for descriptor in self.methods() if descriptor.method is method), None)

    async def start(self, request: AuthStartRequest, session: AuthSessionRecord) -> AuthChallenge:
        del session
        descriptor = self._descriptor_for(request.auth_method)
        if descriptor is None:
            raise ProviderAuthError("AUTH_METHOD_UNAVAILABLE")
        client = await self._client()
        starter = getattr(client, "start_auth", None) if client is not None else None
        if callable(starter):
            raw = await _maybe_await(starter(self.provider_id, request.auth_method.value, dict(request.fields)))
            if isinstance(raw, Mapping):
                return self._safe_challenge(raw, fallback_kind=descriptor.ui_kind)
        if not descriptor.fields:
            raise ProviderAuthError("AUTH_METHOD_UNAVAILABLE")
        return AuthChallenge(
            kind=descriptor.ui_kind,
            metadata={"display_name": self.display_name, "fields": tuple(field.name for field in descriptor.fields)},
        )

    async def submit(self, session: AuthSessionRecord, fields: Mapping[str, str]) -> AuthChallenge:
        descriptor = self._descriptor_for(session.auth_method)
        if descriptor is None:
            raise ProviderAuthError("AUTH_METHOD_UNAVAILABLE")
        client = await self._client()
        submitter = getattr(client, "submit_auth", None) if client is not None else None
        if callable(submitter):
            raw = await _maybe_await(submitter(self.provider_id, session.session_id, session.auth_method.value, dict(fields)))
            if isinstance(raw, Mapping):
                return self._safe_challenge(raw, fallback_kind=descriptor.ui_kind)
        if not descriptor.fields:
            raise ProviderAuthError("AUTH_METHOD_UNAVAILABLE")
        return AuthChallenge(
            kind=descriptor.ui_kind,
            metadata={"display_name": self.display_name, "fields": tuple(field.name for field in descriptor.fields)},
        )

    async def poll(self, session: AuthSessionRecord) -> AuthPollResult:
        try:
            prepared = await self.prepare_authorization(session)
        except ProviderAuthError as exc:
            return AuthPollResult(status=AuthSessionStatus.FAILED, challenge={}, error_code=exc.code)
        if isinstance(prepared, AuthPollResult):
            return prepared
        return await self.verify_authorization(prepared)

    def supports_authorization_recovery(self, session: AuthSessionRecord, *, callback: bool = False) -> bool:
        descriptor = self._descriptor_for(session.auth_method)
        return bool(not callback and self.token_url and descriptor is not None and descriptor.fields)

    async def prepare_authorization(self, session: AuthSessionRecord, *, query: Mapping[str, str] | None = None) -> CredentialPayload | AuthPollResult:
        del query
        descriptor = self._descriptor_for(session.auth_method)
        if descriptor is None:
            return AuthPollResult(status=AuthSessionStatus.FAILED, challenge={}, error_code="AUTH_METHOD_UNAVAILABLE")
        if not descriptor.fields and session.auth_method is not self.auth_method:
            client = await self._client()
            poller = getattr(client, "poll_auth", None) if client is not None else None
            if callable(poller):
                raw = await _maybe_await(poller(self.provider_id, session.session_id, session.challenge))
                parsed = self._parse_poll(raw)
                if parsed is not None:
                    return parsed
            return AuthPollResult(status=AuthSessionStatus.FAILED, challenge={}, error_code="AUTH_METHOD_UNAVAILABLE")
        values = {field.name: _text((session.secret.values if session.secret is not None else {}).get(field.name)) for field in descriptor.fields}
        if any(field.required and not values.get(field.name) for field in descriptor.fields):
            return AuthPollResult(status=AuthSessionStatus.FAILED, challenge={}, error_code="AUTH_CREDENTIAL_MISSING")
        return CredentialPayload(values=await self._prepare_values(values))

    async def verify_authorization(self, credential: CredentialPayload) -> AuthPollResult:
        values = {str(key): _text(value) for key, value in credential.values.items()}
        health, principal = await self._health_probe(values)
        if not health.healthy:
            return AuthPollResult(status=AuthSessionStatus.FAILED, challenge={}, error_code=health.code)
        if not principal:
            return AuthPollResult(status=AuthSessionStatus.FAILED, challenge={}, error_code="AUTH_PROVIDER_UNAVAILABLE")
        if credential.principal_key and credential.principal_key != principal:
            return AuthPollResult(status=AuthSessionStatus.FAILED, challenge={}, error_code="ACCOUNT_PRINCIPAL_MISMATCH")
        return AuthPollResult(
            status=AuthSessionStatus.AUTHORIZED,
            challenge={},
            credential=CredentialPayload(values=values, principal_key=principal),
            principal_key=principal,
            principal_hint=self.principal_hint,
            capabilities=health.capabilities,
        )

    async def callback(self, session: AuthSessionRecord, query: Mapping[str, str]) -> AuthPollResult:
        del query
        return await self.poll(session)

    async def health(self, credential: CredentialPayload) -> HealthResult:
        fields = self.credential_fields or tuple(field for descriptor in self.methods() for field in descriptor.fields)
        values = {field.name: _text(credential.values.get(field.name)) for field in fields}
        if any(field.required and not values.get(field.name) for field in fields):
            return HealthResult(False, "AUTH_CREDENTIAL_MISSING", f"{self.display_name} credential is missing", checked_at=self._now())
        # Token rotation belongs to the health service, which can persist the
        # response before probing it. A standalone health call is read-only.
        access_token = _text(credential.values.get("access_token")) if self.token_url else ""
        if access_token:
            values["access_token"] = access_token
        elif self.token_url:
            client = await self._client()
            if client is None or not (callable(getattr(client, "health", None)) or callable(getattr(client, "probe", None))):
                return HealthResult(False, "AUTH_CREDENTIAL_MISSING", f"{self.display_name} access credential is missing", checked_at=self._now())
        result, principal = await self._health_probe(values)
        if result.healthy and credential.principal_key is not None and principal != credential.principal_key:
            return HealthResult(
                False,
                "ACCOUNT_PRINCIPAL_MISMATCH",
                f"{self.display_name} account identity does not match",
                checked_at=self._now(),
            )
        return result

    def can_refresh_health(self, credential: CredentialPayload) -> bool:
        fields = self.credential_fields or tuple(field for descriptor in self.methods() for field in descriptor.fields)
        return bool(self.token_url and credential.principal_key) and all(not field.required or _text(credential.values.get(field.name)) for field in fields)

    async def refresh_health_credential(self, credential: CredentialPayload) -> CredentialPayload:
        if not self.can_refresh_health(credential):
            raise ProviderAuthError("AUTH_CREDENTIAL_MISSING")
        values = {str(key): _text(value) for key, value in credential.values.items() if key != "access_token"}
        prepared = await self._prepare_values(values)
        if not _text(prepared.get("access_token")):
            raise ProviderAuthError("AUTH_PROVIDER_UNAVAILABLE")
        return CredentialPayload(prepared, principal_key=credential.principal_key, schema_version=credential.schema_version)

    def _safe_challenge(self, raw: Mapping[str, object], *, fallback_kind: str) -> AuthChallenge:
        secret_markers = ("secret", "token", "password", "cookie", "authorization", "credential")
        metadata: dict[str, object] = {}
        for raw_key, value in raw.items():
            key = str(raw_key)
            if any(marker in key.lower() for marker in secret_markers):
                continue
            if isinstance(value, (str, int, float, bool)) or value is None:
                metadata[key] = value
        kind = _text(metadata.pop("kind", None)) or fallback_kind
        return AuthChallenge(kind=kind, metadata=metadata)

    def _parse_poll(self, raw: object) -> AuthPollResult | None:
        if not isinstance(raw, Mapping):
            return None
        status_value = raw.get("status", raw.get("state", raw.get("status_code")))
        status = _text(status_value).casefold()
        code_value = raw.get("code", raw.get("errno"))
        credential_values = self._poll_credential_values(raw)
        success_signal = (
            _truthy(raw.get("authorized")) or status in {"authorized", "success", "ok", "completed", "complete", "200", "1"} or _success_code(code_value)
        )
        if success_signal and credential_values:
            principal = self._principal_from_raw(raw, credential_values)
            if not principal:
                return AuthPollResult(status=AuthSessionStatus.FAILED, challenge={}, error_code="AUTH_PROVIDER_UNAVAILABLE")
            capabilities = self._poll_capabilities(raw)
            return AuthPollResult(
                status=AuthSessionStatus.AUTHORIZED,
                challenge={},
                credential=CredentialPayload(values=credential_values, principal_key=principal),
                principal_key=principal,
                principal_hint=self.principal_hint,
                capabilities=capabilities,
            )
        terminal_code = _poll_error_code(status_value, code_value)
        if terminal_code is not None:
            return AuthPollResult(status=AuthSessionStatus.FAILED, challenge={}, error_code=terminal_code)
        challenge = raw.get("challenge") if isinstance(raw.get("challenge"), Mapping) else raw
        return AuthPollResult(status=AuthSessionStatus.AWAITING_USER, challenge=self._safe_challenge(challenge, fallback_kind="device_code").metadata)

    def _poll_credential_values(self, raw: Mapping[str, object]) -> dict[str, str]:
        """Extract only credential-shaped scalar fields from poll envelopes."""

        field_names = {field.name for descriptor in self.methods() for field in descriptor.fields}
        field_names.update(
            {
                "access_token",
                "refresh_token",
                "token",
                "cookie",
                "client_id",
                "client_secret",
                "device_id",
                "expires_in",
                "token_type",
                "scope",
            }
        )
        values: dict[str, str] = {}

        def collect(value: object, *, explicit: bool = False) -> None:
            if not isinstance(value, Mapping):
                return
            for raw_key, raw_value in value.items():
                key = _canonical_credential_key(raw_key)
                if key in field_names and (explicit or key in field_names):
                    text = _text(raw_value)
                    if text:
                        values[key] = text
            for nested_key in ("credential", "credentials", "tokens", "token_data", "data", "result"):
                nested = value.get(nested_key)
                if isinstance(nested, Mapping):
                    collect(nested, explicit=True)

        collect(raw)
        return values

    def _poll_capabilities(self, raw: Mapping[str, object]) -> dict[str, bool]:
        for key in ("capabilities", "ability", "permissions"):
            value = raw.get(key)
            if isinstance(value, Mapping):
                return {str(name): _truthy(enabled) for name, enabled in value.items() if isinstance(enabled, (bool, int, str))}
            data = raw.get("data")
            if isinstance(data, Mapping) and isinstance(data.get(key), Mapping):
                nested = data[key]
                return {str(name): _truthy(enabled) for name, enabled in nested.items() if isinstance(enabled, (bool, int, str))}
        return {}

    async def _health_probe(self, values: Mapping[str, str]) -> tuple[HealthResult, str | None]:
        try:
            client = await self._client()
            if client is None:
                return self._unavailable(), None
            probe = getattr(client, "health", None) or getattr(client, "probe", None)
            if callable(probe):
                try:
                    raw = await _maybe_await(probe(dict(values)))
                except TypeError:
                    raw = await _maybe_await(probe(values))
                return self._parse_health(raw, values)
            if not self.health_url:
                return self._unavailable(), None
            headers = self._headers(values)
            method = getattr(client, self.health_http_method.lower(), None)
            if not callable(method):
                return self._unavailable(), None
            kwargs: dict[str, object] = {"headers": headers, "follow_redirects": False}
            if self.health_http_method.lower() == "post":
                kwargs["json"] = self._health_body(values)
            response = await _maybe_await(method(self.health_url, **kwargs))
            status = getattr(response, "status_code", 200)
            if error_code := status_error(status):
                raise ProviderAuthError(error_code)
            raw = await _response_json(response)
            return self._parse_health(raw, values)
        except ProviderAuthError as exc:
            return HealthResult(False, exc.code, f"{self.display_name} account health failed", checked_at=self._now()), None
        except Exception:
            # A transport/SDK exception does not prove that credentials are
            # invalid.  Keep unauthorized for explicit provider responses and
            # classify unexpected probe failures as unavailable.
            return self._unavailable(), None

    def _parse_health(self, raw: object, values: Mapping[str, str]) -> tuple[HealthResult, str | None]:
        if isinstance(raw, HealthResult):
            principal = _text(values.get("principal_key")) or self._principal_from_raw({}, values)
            return raw, principal if raw.healthy else None
        if not isinstance(raw, Mapping):
            return self._unavailable(), None
        if error_code := self._health_response_error(raw):
            return HealthResult(False, error_code, f"{self.display_name} account health failed", checked_at=self._now()), None
        healthy = (
            _truthy(raw.get("healthy"))
            or _truthy(raw.get("ok"))
            or raw.get("status") in {200, "200", "ok", "OK", "success", "SUCCESS"}
            or raw.get("code") in {0, "0", 200, "200"}
            or raw.get("errno") in {0, "0"}
            or raw.get("res_code") in {0, "0"}
        )
        if not healthy:
            return self._unavailable(), None
        principal = self._principal_from_raw(raw, values)
        if not principal:
            return self._unavailable(), None
        capabilities = self._verified_capabilities(values)
        return (
            HealthResult(
                True,
                "OK",
                f"{self.display_name} account is healthy",
                checked_at=self._now(),
                capabilities=capabilities,
            ),
            principal,
        )

    def _verified_capabilities(self, values: Mapping[str, str]) -> dict[str, bool]:
        del values
        return {str(key): bool(value) for key, value in self.verified_capabilities.items()}

    def _principal_from_raw(self, raw: Mapping[str, object], values: Mapping[str, str]) -> str:
        for key in ("principal", "principal_key", "user_id", "uid", "account_id", "id"):
            value = _text(raw.get(key))
            if value:
                return value[:256]
        for container_key in ("data", "result", "user", "account", "credential"):
            nested = raw.get(container_key)
            if isinstance(nested, Mapping):
                principal = self._principal_from_raw(nested, values)
                if principal:
                    return principal
        material = "\x00".join(f"{key}={values.get(key, '')}" for key in sorted(values))
        return hashlib.sha256(material.encode("utf-8")).hexdigest()[:32] if material.strip("\x00=") else ""

    def _health_body(self, values: Mapping[str, str]) -> dict[str, str]:
        return dict(values)

    def _token_response_error(self, raw: Mapping[str, object]) -> str | None:
        return _token_envelope_error(raw)

    def _health_response_error(self, raw: Mapping[str, object]) -> str | None:
        return _health_envelope_error(raw)

    async def _prepare_values(self, values: Mapping[str, str]) -> dict[str, str]:
        """Exchange provider refresh/API credentials before the health probe."""
        prepared = {str(key): _text(value) for key, value in values.items() if _text(value)}
        if not self.token_url:
            return prepared
        # An already usable access token does not need to be sent to a refresh
        # endpoint.  Only exchange when a refresh credential is present.
        if prepared.get("access_token") and not prepared.get("refresh_token"):
            return prepared
        client = await self._client()
        # Semantic clients own their credential contract and are used by the
        # deterministic unit/runtime adapters without a second HTTP exchange.
        if client is None or callable(getattr(client, "health", None)) or callable(getattr(client, "probe", None)):
            return prepared
        try:
            body = self._token_body(prepared)
            raw = await request_json(
                client,
                self.token_method,
                self.token_url,
                headers=self._token_headers(prepared),
                params=self._token_params(prepared),
                json=body,
            )
        except ProviderAuthError:
            raise
        if not isinstance(raw, Mapping):
            raise ProviderAuthError("AUTH_PROVIDER_UNAVAILABLE")
        envelope_error = self._token_response_error(raw)
        if envelope_error:
            raise ProviderAuthError(envelope_error)
        payload = raw.get("data") if isinstance(raw.get("data"), Mapping) else raw
        access = _text(payload.get("access_token") or payload.get("accessToken") or payload.get("token"))
        refresh = _text(payload.get("refresh_token") or payload.get("refreshToken"))
        if self.token_url and not access:
            # A provider may use an already supplied access token even when its
            # refresh endpoint is configured; do not manufacture one.
            raise ProviderAuthError("AUTH_PROVIDER_UNAUTHORIZED")
        if access:
            prepared["access_token"] = access
        if refresh:
            prepared["refresh_token"] = refresh
        for key in ("sub", "user_id", "uid", "account_id", "principal"):
            value = _text(payload.get(key))
            if value:
                prepared["principal_key"] = value
                break
        return prepared

    def _token_body(self, values: Mapping[str, str]) -> dict[str, str]:
        if self.provider_id == "aliyun":
            return {"grant_type": "refresh_token", "refresh_token": values.get("refresh_token", "")}
        if self.provider_id in {"pikpak", "thunder"}:
            return {
                "client_id": values.get("client_id") or getattr(self, "client_id_default", ""),
                "client_secret": values.get("client_secret") or getattr(self, "client_secret_default", ""),
                "grant_type": "refresh_token",
                "refresh_token": values.get("refresh_token", ""),
            }
        if self.provider_id == "pan123":
            return {"clientID": values.get("client_id", ""), "clientSecret": values.get("client_secret", "")}
        return dict(values)

    def _token_params(self, values: Mapping[str, str]) -> Mapping[str, object] | None:
        return None

    def _token_headers(self, values: Mapping[str, str]) -> Mapping[str, str]:
        return {"Accept": "application/json", "Content-Type": "application/json", "User-Agent": "SubNotifyHub/2"}

    def _headers(self, values: Mapping[str, str]) -> dict[str, str]:
        headers = {"Accept": "application/json", "User-Agent": "SubNotifyHub/2"}
        token = _text(values.get("access_token") or values.get("refresh_token"))
        cookie = _text(values.get("cookie"))
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if cookie:
            headers["Cookie"] = cookie
        return headers

    async def _client(self) -> Any | None:
        client = self.client
        if client is None and self.client_factory is not None:
            client = self.client_factory()
        return await _maybe_await(client)

    def _now(self) -> datetime:
        value = self.clock()
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    def _unavailable(self) -> HealthResult:
        return HealthResult(False, "AUTH_PROVIDER_UNAVAILABLE", f"{self.display_name} health transport is unavailable", checked_at=self._now())

    def _unauthorized(self) -> HealthResult:
        return HealthResult(False, "AUTH_PROVIDER_UNAUTHORIZED", f"{self.display_name} account health failed", checked_at=self._now())


async def _maybe_await(value: Any) -> Any:
    return await maybe_await(value)


async def _response_json(response: Any) -> object:
    result = response.json()
    return await maybe_await(result)


def secret_field(name: str, *, max_length: int = 4096) -> CredentialFieldDescriptor:
    return CredentialFieldDescriptor(name=name, required=True, secret=True, max_length=max_length)


__all__ = ["GenericHttpAuthProvider", "secret_field"]
