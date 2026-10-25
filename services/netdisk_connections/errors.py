from __future__ import annotations

from types import MappingProxyType
from typing import Mapping


class NetdiskConnectionError(RuntimeError):
    code = "NETDISK_CONNECTION_ERROR"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        details: Mapping[str, tuple[str, ...]] | None = None,
    ) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code
        self.details = MappingProxyType({str(kind): tuple(str(value) for value in values) for kind, values in (details or {}).items()})


class NetdiskStoreUnavailableError(NetdiskConnectionError):
    code = "NETDISK_STORE_UNAVAILABLE"

    def __init__(self) -> None:
        super().__init__("netdisk connection store is unavailable")


class NetdiskCredentialError(NetdiskConnectionError):
    """Stable boundary error for keyring and decryption failures."""

    def __init__(self, code: str) -> None:
        normalized = code if code in {"CREDENTIAL_KEY_MISSING", "CREDENTIAL_DECRYPT_FAILED"} else "CREDENTIAL_DECRYPT_FAILED"
        message = "netdisk credential material is unavailable" if normalized == "CREDENTIAL_KEY_MISSING" else "netdisk credential material cannot be decrypted"
        super().__init__(message, code=normalized)


class ProviderUnknownError(NetdiskConnectionError):
    code = "NETDISK_PROVIDER_UNKNOWN"

    def __init__(self) -> None:
        super().__init__("netdisk provider is unknown")


class AccountNotConnectedError(NetdiskConnectionError):
    code = "ACCOUNT_NOT_CONNECTED"

    def __init__(self) -> None:
        super().__init__("netdisk account is not connected")


class AccountInUseError(NetdiskConnectionError):
    code = "ACCOUNT_IN_USE"

    def __init__(self, references: Mapping[str, tuple[str, ...]]) -> None:
        super().__init__("netdisk account is used by active work", details=references)


class AccountReferencedError(NetdiskConnectionError):
    code = "ACCOUNT_REFERENCED"

    def __init__(self, references: Mapping[str, tuple[str, ...]]) -> None:
        super().__init__("netdisk account is referenced by policy", details=references)


class ProviderHealthFailedError(NetdiskConnectionError):
    code = "PROVIDER_HEALTH_FAILED"

    def __init__(self) -> None:
        super().__init__("netdisk provider health check failed")


class AccountPrincipalMismatchError(NetdiskConnectionError):
    code = "ACCOUNT_PRINCIPAL_MISMATCH"

    def __init__(self) -> None:
        super().__init__("authorized principal does not match the account")


class AuthMethodUnavailableError(NetdiskConnectionError):
    code = "AUTH_METHOD_UNAVAILABLE"

    def __init__(self) -> None:
        super().__init__("requested authorization method is unavailable")


class AuthSessionLimitError(NetdiskConnectionError):
    code = "AUTH_SESSION_LIMIT"

    def __init__(self) -> None:
        super().__init__("too many active authorization sessions")


class AuthStartRateLimitedError(NetdiskConnectionError):
    code = "AUTH_START_RATE_LIMITED"

    def __init__(self) -> None:
        super().__init__("authorization start is rate limited")


class AuthSessionNotFoundError(NetdiskConnectionError):
    code = "AUTH_SESSION_NOT_FOUND"

    def __init__(self) -> None:
        super().__init__("authorization session is not available")


class AuthSessionExpiredError(NetdiskConnectionError):
    code = "AUTH_SESSION_EXPIRED"

    def __init__(self) -> None:
        super().__init__("authorization session has expired")


class AuthStateInvalidError(NetdiskConnectionError):
    code = "AUTH_STATE_INVALID"

    def __init__(self) -> None:
        super().__init__("authorization state is invalid")


class AuthSessionConsumedError(NetdiskConnectionError):
    code = "AUTH_SESSION_ALREADY_CONSUMED"

    def __init__(self) -> None:
        super().__init__("authorization session has already been consumed")


class AuthPollLeaseConflictError(NetdiskConnectionError):
    code = "AUTH_POLL_LEASE_CONFLICT"

    def __init__(self) -> None:
        super().__init__("authorization poll lease is unavailable")


class CredentialFieldsInvalidError(NetdiskConnectionError):
    code = "CREDENTIAL_FIELDS_INVALID"

    def __init__(self) -> None:
        super().__init__("authorization fields are invalid")


__all__ = [
    "AccountInUseError",
    "AccountNotConnectedError",
    "AccountPrincipalMismatchError",
    "AccountReferencedError",
    "AuthMethodUnavailableError",
    "AuthPollLeaseConflictError",
    "AuthSessionConsumedError",
    "AuthSessionExpiredError",
    "AuthSessionLimitError",
    "AuthSessionNotFoundError",
    "AuthStartRateLimitedError",
    "AuthStateInvalidError",
    "CredentialFieldsInvalidError",
    "NetdiskConnectionError",
    "NetdiskCredentialError",
    "NetdiskStoreUnavailableError",
    "ProviderHealthFailedError",
    "ProviderUnknownError",
]
