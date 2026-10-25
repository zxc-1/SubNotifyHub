from __future__ import annotations


class NetdiskStoreError(RuntimeError):
    code = "NETDISK_STORE_ERROR"


class SchemaMigrationError(NetdiskStoreError):
    code = "NETDISK_SCHEMA_CHECKSUM_MISMATCH"


class CredentialRevisionConflictError(NetdiskStoreError):
    code = "CREDENTIAL_REVISION_CONFLICT"


class OpenListFrozenError(NetdiskStoreError):
    code = "OPENLIST_FROZEN"


class OpenListFreezeRequiredError(NetdiskStoreError):
    code = "ROUTE_NOT_READY"


class AccountProviderMismatchError(NetdiskStoreError):
    code = "ACCOUNT_PROVIDER_MISMATCH"


class AccountPrincipalMismatchError(NetdiskStoreError):
    code = "ACCOUNT_PRINCIPAL_MISMATCH"


class AccountNotFoundError(NetdiskStoreError):
    code = "ACCOUNT_NOT_FOUND"


class AccountNotConnectedError(NetdiskStoreError):
    code = "ACCOUNT_NOT_CONNECTED"


class AccountAlreadyExistsError(NetdiskStoreError):
    code = "ACCOUNT_ALREADY_EXISTS"


class AuthSessionNotFoundError(NetdiskStoreError):
    code = "AUTH_SESSION_NOT_FOUND"


class AuthSessionExpiredError(NetdiskStoreError):
    code = "AUTH_SESSION_EXPIRED"


class AuthStateInvalidError(NetdiskStoreError):
    code = "AUTH_STATE_INVALID"


class AuthSessionConsumedError(NetdiskStoreError):
    code = "AUTH_SESSION_ALREADY_CONSUMED"


class AuthSessionLimitError(NetdiskStoreError):
    code = "AUTH_SESSION_LIMIT"


class AuthStartRateLimitedError(NetdiskStoreError):
    code = "AUTH_START_RATE_LIMITED"


class PollLeaseConflictError(NetdiskStoreError):
    code = "AUTH_POLL_LEASE_CONFLICT"


class TaskSecretConflictError(NetdiskStoreError):
    code = "TASK_SECRET_CONFLICT"


class TaskSecretMismatchError(NetdiskStoreError):
    code = "TASK_SECRET_OWNER_MISMATCH"


class AccountReferenceError(NetdiskStoreError):
    code = "ACCOUNT_REFERENCED"


__all__ = [
    "AccountAlreadyExistsError",
    "AccountNotConnectedError",
    "AccountNotFoundError",
    "AccountPrincipalMismatchError",
    "AccountProviderMismatchError",
    "AccountReferenceError",
    "AuthSessionConsumedError",
    "AuthSessionExpiredError",
    "AuthSessionLimitError",
    "AuthSessionNotFoundError",
    "AuthStartRateLimitedError",
    "AuthStateInvalidError",
    "CredentialRevisionConflictError",
    "NetdiskStoreError",
    "OpenListFreezeRequiredError",
    "OpenListFrozenError",
    "PollLeaseConflictError",
    "SchemaMigrationError",
    "TaskSecretConflictError",
    "TaskSecretMismatchError",
]
