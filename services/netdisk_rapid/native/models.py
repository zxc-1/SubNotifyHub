from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256

from domain.netdisk_connections.enums import RouteMode


def scoped_source_identity(identity: str, scope_root_ref: str | None) -> str:
    if scope_root_ref is None:
        return identity
    return f"{identity}:scope:{sha256(scope_root_ref.encode()).hexdigest()}"


@dataclass(frozen=True, slots=True)
class SourceLocator:
    provider_id: str
    share_id: str
    entry_ref: str
    entry_path: str

    def __post_init__(self) -> None:
        for field_name in ("provider_id", "share_id", "entry_ref", "entry_path"):
            value = str(getattr(self, field_name) or "").strip()
            if not value:
                raise ValueError(f"{field_name} cannot be blank")
            object.__setattr__(self, field_name, value)


@dataclass(frozen=True, slots=True)
class SourceTreeEntry:
    provider_id: str
    identity: str
    entry_ref: str
    entry_path: str
    name: str
    size: int
    is_dir: bool

    def __post_init__(self) -> None:
        for field_name in ("provider_id", "identity", "entry_ref", "entry_path", "name"):
            value = str(getattr(self, field_name) or "").strip()
            if not value:
                raise ValueError(f"{field_name} cannot be blank")
            object.__setattr__(self, field_name, value)
        if not isinstance(self.size, int) or isinstance(self.size, bool) or self.size < 0:
            raise ValueError("size must be non-negative")
        if not isinstance(self.is_dir, bool):
            raise ValueError("is_dir must be boolean")


@dataclass(frozen=True, slots=True)
class SourceRoot:
    locator: SourceLocator
    is_dir: bool

    def __post_init__(self) -> None:
        if not isinstance(self.locator, SourceLocator):
            raise ValueError("locator must be SourceLocator")
        if not isinstance(self.is_dir, bool):
            raise ValueError("is_dir must be boolean")


@dataclass(frozen=True, slots=True)
class SelectionPreview:
    file_count: int
    total_bytes: int
    truncated: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.file_count, int) or isinstance(self.file_count, bool) or self.file_count < 0:
            raise ValueError("file_count must be non-negative")
        if not isinstance(self.total_bytes, int) or isinstance(self.total_bytes, bool) or self.total_bytes < 0:
            raise ValueError("total_bytes must be non-negative")
        if not isinstance(self.truncated, bool):
            raise ValueError("truncated must be boolean")


@dataclass(frozen=True, slots=True)
class SourceTreePage:
    entries: tuple[SourceTreeEntry, ...]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class RouteSnapshot:
    provider_id: str
    source_account_id: str | None
    target_account_id: str | None
    route_mode: RouteMode
    configured_route_mode: RouteMode
    route_revision: int
    source_credential_revision: int | None
    target_credential_revision: int | None
    rollout_percent: int
    canary_selected: bool

    def __post_init__(self) -> None:
        provider_id = str(self.provider_id or "").strip()
        if not provider_id:
            raise ValueError("provider_id cannot be blank")
        object.__setattr__(self, "provider_id", provider_id)
        for field_name in ("source_account_id", "target_account_id"):
            value = getattr(self, field_name)
            if value is not None:
                normalized = str(value).strip()
                if not normalized:
                    raise ValueError(f"{field_name} cannot be blank")
                object.__setattr__(self, field_name, normalized)
        for field_name in ("route_mode", "configured_route_mode"):
            try:
                mode = getattr(self, field_name)
                normalized_mode = mode if isinstance(mode, RouteMode) else RouteMode(str(mode))
            except ValueError as exc:
                raise ValueError(f"unsupported {field_name}") from exc
            object.__setattr__(self, field_name, normalized_mode)
        if not isinstance(self.route_revision, int) or isinstance(self.route_revision, bool) or self.route_revision < 1:
            raise ValueError("route_revision must be positive")
        for field_name in ("source_credential_revision", "target_credential_revision"):
            value = getattr(self, field_name)
            if value is not None and (not isinstance(value, int) or isinstance(value, bool) or value < 1):
                raise ValueError(f"{field_name} must be positive")
        if not isinstance(self.rollout_percent, int) or isinstance(self.rollout_percent, bool) or not 0 <= self.rollout_percent <= 100:
            raise ValueError("rollout_percent must be between 0 and 100")
        if not isinstance(self.canary_selected, bool):
            raise ValueError("canary_selected must be boolean")
