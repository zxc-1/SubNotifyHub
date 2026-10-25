"""Pure domain contracts for managed netdisk connections."""

from .enums import AccountStatus, AuthMethod, AuthSessionStatus, RouteMode
from .models import (
    AuthChallenge,
    AuthMethodDescriptor,
    AuthPollLease,
    AuthPollResult,
    AuthSessionRecord,
    AuthStartRequest,
    CredentialFieldDescriptor,
    CredentialPayload,
    HealthResult,
    NetdiskAccountView,
    ProviderDescriptor,
    ProviderRoute,
)

__all__ = [
    "AccountStatus",
    "AuthChallenge",
    "AuthMethod",
    "AuthMethodDescriptor",
    "AuthPollLease",
    "AuthPollResult",
    "AuthSessionRecord",
    "AuthSessionStatus",
    "AuthStartRequest",
    "CredentialFieldDescriptor",
    "CredentialPayload",
    "HealthResult",
    "NetdiskAccountView",
    "ProviderDescriptor",
    "ProviderRoute",
    "RouteMode",
]
