from __future__ import annotations

from typing import Any

from services.netdisk_rapid.errors import NetdiskRapidError

from .protocols import SourceTreeProvider


class NativeProviderRegistry:
    def __init__(self, providers: tuple[Any, ...] = ()) -> None:
        self._providers: dict[str, Any] = {}
        for provider in providers:
            self.register(provider)

    def register(self, provider: Any) -> None:
        provider_id = str(getattr(provider, "provider_id", "") or "").strip()
        if not provider_id:
            raise ValueError("native provider_id cannot be blank")
        if provider_id in self._providers:
            raise ValueError(f"native provider already registered: {provider_id}")
        self._providers[provider_id] = provider

    def get(self, provider_id: str) -> Any | None:
        return self._providers.get(str(provider_id or "").strip())

    def require(self, provider_id: str) -> Any:
        provider = self.get(provider_id)
        if provider is None:
            raise NetdiskRapidError("NATIVE_PROVIDER_NOT_IMPLEMENTED", "native source provider is unavailable")
        return provider

    def require_source_tree_provider(self, provider_id: str) -> SourceTreeProvider:
        provider = self.require(provider_id)
        if not hasattr(provider, "resolve_root") or not hasattr(provider, "expand_selection"):
            raise NetdiskRapidError("NATIVE_PROVIDER_NOT_IMPLEMENTED", "native source provider is unavailable")
        return provider

    def provider_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._providers))


__all__ = ["NativeProviderRegistry"]
