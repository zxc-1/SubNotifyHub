from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import Mapping

from .enums import AccountStatus, AuthMethod, AuthSessionStatus, RouteMode


def _immutable_mapping(value: Mapping[str, object] | None) -> Mapping[str, object]:
    return MappingProxyType(dict(value or {}))


@dataclass(frozen=True, slots=True)
class CredentialPayload:
    """Short-lived decrypted provider material; never expose it in repr/logs."""

    values: Mapping[str, object] = field(default_factory=dict, repr=False)
    principal_key: str | None = field(default=None, repr=False)
    schema_version: int = 1

    def __post_init__(self) -> None:
        object.__setattr__(self, "values", _immutable_mapping(self.values))

    def as_mapping(self) -> dict[str, object]:
        return dict(self.values)


@dataclass(frozen=True, slots=True)
class NetdiskAccountView:
    account_id: str
    provider_id: str
    label: str
    principal_hint: str
    auth_method: AuthMethod
    status: AccountStatus
    credential_revision: int
    capabilities: Mapping[str, bool]
    last_health_code: str | None
    last_checked_at: datetime | None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "capabilities", MappingProxyType({str(k): bool(v) for k, v in self.capabilities.items()}))


@dataclass(frozen=True, slots=True)
class AuthPollLease:
    session_id: str
    owner_id: str
    poll_revision: int
    lease_until: datetime

    def __post_init__(self) -> None:
        if self.poll_revision < 0:
            raise ValueError("poll_revision cannot be negative")


@dataclass(frozen=True, slots=True)
class AuthPollResult:
    status: AuthSessionStatus
    challenge: Mapping[str, object]
    credential: CredentialPayload | None = field(default=None, repr=False)
    principal_key: str | None = field(default=None, repr=False)
    principal_hint: str | None = None
    error_code: str | None = None
    capabilities: Mapping[str, bool] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "challenge", _immutable_mapping(self.challenge))
        object.__setattr__(self, "capabilities", MappingProxyType({str(key): bool(value) for key, value in self.capabilities.items()}))


@dataclass(frozen=True, slots=True)
class AuthSessionRecord:
    session_id: str
    provider_id: str
    auth_method: AuthMethod
    status: AuthSessionStatus
    admin_session_hash: str
    expires_at: datetime
    state_hash: str | None = None
    secret: CredentialPayload | None = field(default=None, repr=False)
    challenge: Mapping[str, object] = field(default_factory=dict)
    account_id: str | None = None
    replace_account_id: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    consumed_at: datetime | None = None
    poll_owner_id: str | None = None
    poll_lease_until: datetime | None = None
    poll_revision: int = 0
    created_at: datetime | None = None
    updated_at: datetime | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "challenge", _immutable_mapping(self.challenge))
        if self.poll_revision < 0:
            raise ValueError("poll_revision cannot be negative")


@dataclass(frozen=True, slots=True)
class ProviderRoute:
    provider_id: str
    route_mode: RouteMode | str
    rollout_percent: int = 0
    source_account_id: str | None = None
    revision: int = 1
    updated_at: datetime | None = None

    def __post_init__(self) -> None:
        try:
            mode = self.route_mode if isinstance(self.route_mode, RouteMode) else RouteMode(str(self.route_mode))
        except ValueError as exc:
            raise ValueError("unsupported route_mode") from exc
        if not isinstance(self.rollout_percent, int) or isinstance(self.rollout_percent, bool) or not 0 <= self.rollout_percent <= 100:
            raise ValueError("rollout_percent must be between 0 and 100")
        if self.revision < 1:
            raise ValueError("revision must be positive")
        object.__setattr__(self, "route_mode", mode)


@dataclass(frozen=True, slots=True)
class CredentialFieldDescriptor:
    name: str
    required: bool = True
    secret: bool = True
    max_length: int = 4096

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("credential field name cannot be empty")
        if self.max_length < 1:
            raise ValueError("max_length must be positive")


@dataclass(frozen=True, slots=True)
class AuthMethodDescriptor:
    method: AuthMethod
    ui_kind: str
    fields: tuple[CredentialFieldDescriptor, ...] = ()


@dataclass(frozen=True, slots=True)
class ProviderDescriptor:
    provider_id: str
    display_name: str
    icon_key: str
    account_requirement: str = "required"
    auth_methods: tuple[AuthMethodDescriptor, ...] = ()
    capabilities: Mapping[str, bool] = field(default_factory=dict)
    implementation_state: str = "legacy_only"
    connected_count: int = 0
    default_account_id: str | None = None
    status_code: str | None = None
    status_message: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "capabilities", MappingProxyType({str(k): bool(v) for k, v in self.capabilities.items()}))
        if self.connected_count < 0:
            raise ValueError("connected_count cannot be negative")


@dataclass(frozen=True, slots=True)
class AuthStartRequest:
    provider_id: str
    auth_method: AuthMethod
    admin_session_hash: str
    label: str = ""
    replace_account_id: str | None = None
    fields: Mapping[str, str] = field(default_factory=dict, repr=False)
    callback_url: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "fields", MappingProxyType({str(k): str(v) for k, v in self.fields.items()}))


@dataclass(frozen=True, slots=True)
class AuthChallenge:
    kind: str
    metadata: Mapping[str, object] = field(default_factory=dict)
    expires_at: datetime | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "metadata", _immutable_mapping(self.metadata))


@dataclass(frozen=True, slots=True)
class HealthResult:
    healthy: bool
    code: str
    message: str = ""
    checked_at: datetime | None = None
    capabilities: Mapping[str, bool] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "capabilities", MappingProxyType({str(k): bool(v) for k, v in self.capabilities.items()}))
