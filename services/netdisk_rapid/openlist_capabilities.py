from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Literal, Protocol

from services.netdisk_rapid.errors import NetdiskRapidError

CapabilityMode = Literal["discovered", "legacy_create_probe"]


@dataclass(frozen=True, slots=True)
class OpenListProviderCapability:
    provider: str
    configured: bool
    temporary_storage: bool
    message: str | None = None

    @property
    def ready(self) -> bool:
        return self.configured and self.temporary_storage


@dataclass(frozen=True, slots=True)
class OpenListCapabilities:
    mode: CapabilityMode
    providers: tuple[OpenListProviderCapability, ...]
    checked_at: datetime

    def for_provider(self, provider: str) -> OpenListProviderCapability | None:
        return next((item for item in self.providers if item.provider == provider), None)


class OpenListCapabilityClient(Protocol):
    async def get_storage_capabilities(self) -> OpenListCapabilities:
        raise NotImplementedError


class OpenListCapabilityGateway:
    """Historical capability records can be decoded; remote probes are retired."""

    def __init__(
        self, client: OpenListCapabilityClient, *, ttl_seconds: int = 60, clock: Callable[[], datetime] | None = None, credential_gateway: object | None = None
    ) -> None:
        del client, ttl_seconds, clock, credential_gateway

    async def _retired(self, *_args, **_kwargs):
        raise NetdiskRapidError("OPENLIST_RETIRED", "OpenList capability probes are retired")

    get_capabilities = require_temporary_storage = require_source_ready = _retired
