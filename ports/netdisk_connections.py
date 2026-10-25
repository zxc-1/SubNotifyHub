from __future__ import annotations

from abc import abstractmethod
from collections.abc import Mapping
from contextlib import AbstractAsyncContextManager
from datetime import datetime
from typing import Any, Protocol, runtime_checkable

from domain.netdisk_connections.models import (
    AuthChallenge,
    AuthPollLease,
    AuthPollResult,
    AuthSessionRecord,
    AuthStartRequest,
    CredentialPayload,
    HealthResult,
    NetdiskAccountView,
)


class ProviderAuthError(RuntimeError):
    """Provider-side error with a stable, non-sensitive code."""

    def __init__(self, code: str = "AUTH_PROVIDER_FAILED") -> None:
        self.code = str(code or "AUTH_PROVIDER_FAILED")[:80]
        super().__init__(self.code)


_SECRET_NAME_PARTS = ("token", "secret", "cookie", "password", "verifier", "authorization", "credential")
_SAFE_CHALLENGE_KEYS = {
    "kind",
    "authorize_url",
    "qr_image",
    "expires_at",
    "channel",
    "poll_after_ms",
    "user_code",
    "verification_uri",
    "verification_uri_complete",
    "display_name",
    "label",
}


def _is_secret_key(key: str) -> bool:
    lowered = key.strip().lower()
    return any(part in lowered for part in _SECRET_NAME_PARTS) and lowered not in {"display_name"}


def sanitize_challenge(challenge: AuthChallenge | Mapping[str, object] | None) -> tuple[str, dict[str, object], dict[str, object]]:
    """Split provider challenge metadata from encrypted one-time material."""

    if isinstance(challenge, AuthChallenge):
        kind = challenge.kind
        source: dict[str, object] = dict(challenge.metadata)
        if challenge.expires_at is not None:
            source.setdefault("expires_at", challenge.expires_at)
    elif isinstance(challenge, Mapping):
        source = dict(challenge)
        kind = str(source.pop("kind", "secret_form"))
    else:
        raise ProviderAuthError("AUTH_CHALLENGE_INVALID")

    safe: dict[str, object] = {"kind": kind}
    secret: dict[str, object] = {}
    for raw_key, value in source.items():
        key = str(raw_key)
        if _is_secret_key(key) or key not in _SAFE_CHALLENGE_KEYS:
            if isinstance(value, (str, int, float, bool)):
                secret[key] = value
            continue
        if isinstance(value, datetime):
            safe[key] = value.isoformat()
        elif isinstance(value, (str, int, float, bool)) or value is None:
            safe[key] = value
    return kind, safe, secret


@runtime_checkable
class CredentialResolver(Protocol):
    @abstractmethod
    def lease(self, account_id: str) -> AbstractAsyncContextManager[CredentialPayload]:
        """Lease decrypted credentials only for the duration of a provider call."""


@runtime_checkable
class NetdiskConnectionStore(Protocol):
    async def initialize(self) -> None: ...

    async def list_accounts(self, provider_id: str | None = None) -> tuple[NetdiskAccountView, ...]: ...

    async def save_account_with_credential(self, account: NetdiskAccountView, payload: CredentialPayload) -> NetdiskAccountView: ...

    async def update_account(self, account_id: str, patch: Mapping[str, object]) -> NetdiskAccountView: ...

    async def update_credential(self, account_id: str, expected_revision: int, payload: CredentialPayload) -> NetdiskAccountView: ...

    async def create_auth_session(self, session: AuthSessionRecord) -> None: ...

    async def reserve_auth_session_start(
        self,
        session: AuthSessionRecord,
        *,
        max_active_sessions: int,
        start_interval_seconds: float,
        now: datetime | None = None,
    ) -> None: ...

    async def consume_auth_session(self, session_id: str, expected_state_hash: str) -> AuthSessionRecord: ...

    async def claim_auth_session_poll(self, session_id: str, owner_id: str, lease_until: datetime) -> AuthPollLease | None: ...

    async def finish_auth_session_poll(
        self,
        lease: AuthPollLease,
        result: AuthPollResult,
        *,
        secret: CredentialPayload | None = None,
    ) -> AuthSessionRecord: ...

    async def complete_auth_session_authorization(
        self,
        session_id: str,
        result: AuthPollResult,
        *,
        account: NetdiskAccountView | None,
        lease: AuthPollLease | None = None,
    ) -> AuthSessionRecord: ...


@runtime_checkable
class AuthProvider(Protocol):
    provider_id: str

    def methods(self) -> tuple[Any, ...]: ...

    async def start(self, request: AuthStartRequest, session: AuthSessionRecord) -> AuthChallenge: ...

    async def submit(self, session: AuthSessionRecord, fields: Mapping[str, str]) -> AuthChallenge: ...

    async def poll(self, session: AuthSessionRecord) -> AuthPollResult: ...

    async def callback(self, session: AuthSessionRecord, query: Mapping[str, str]) -> AuthPollResult: ...

    async def health(self, credential: CredentialPayload) -> HealthResult: ...


@runtime_checkable
class HealthProvider(Protocol):
    async def health(self, credential: CredentialPayload) -> HealthResult: ...


@runtime_checkable
class ActiveRapidAccountUsage(Protocol):
    async def references(self, account_id: str) -> Mapping[str, tuple[str, ...]]: ...


# Backward-compatible name retained for integrations compiled against Task 2.
AccountReferenceChecker = ActiveRapidAccountUsage


@runtime_checkable
class ProviderClientFactory(Protocol):
    def build(self, account: NetdiskAccountView, credential: CredentialPayload) -> Any: ...
