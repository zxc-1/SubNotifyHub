from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any, Protocol, runtime_checkable

from domain.netdisk_connections.models import (
    AuthChallenge,
    AuthPollResult,
    AuthSessionRecord,
    AuthStartRequest,
    CredentialPayload,
    HealthResult,
)
from ports.netdisk_connections import ProviderAuthError, sanitize_challenge


@runtime_checkable
class AuthProvider(Protocol):
    provider_id: str

    def methods(self) -> tuple[Any, ...]: ...

    async def start(self, request: AuthStartRequest, session: AuthSessionRecord) -> AuthChallenge: ...

    async def submit(self, session: AuthSessionRecord, fields: Mapping[str, str]) -> AuthChallenge: ...

    async def poll(self, session: AuthSessionRecord) -> AuthPollResult: ...

    async def callback(self, session: AuthSessionRecord, query: Mapping[str, str]) -> AuthPollResult: ...

    async def health(self, credential: CredentialPayload) -> HealthResult: ...


class ProviderAuthMixin:
    """Small helper base for adapters; it does not make network calls."""

    provider_id: str

    def methods(self) -> tuple[Any, ...]:
        return ()

    @staticmethod
    def validate_challenge(challenge: AuthChallenge | Mapping[str, object]) -> AuthChallenge:
        kind, safe, _ = sanitize_challenge(challenge)
        expires_at = safe.get("expires_at")
        parsed = None
        if isinstance(expires_at, str):
            try:
                parsed = datetime.fromisoformat(expires_at)
            except ValueError:
                parsed = None
        return AuthChallenge(kind=kind, metadata=safe, expires_at=parsed)


__all__ = ["AuthProvider", "ProviderAuthError", "ProviderAuthMixin", "sanitize_challenge"]
