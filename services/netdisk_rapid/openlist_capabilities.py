from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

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
