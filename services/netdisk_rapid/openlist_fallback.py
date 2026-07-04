from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.dynamic_storage import OpenListDynamicTemplateRegistry
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import DetectedShare, RangeReader, SourceObject


@dataclass(frozen=True)
class OpenListFallbackResult:
    source: SourceObject
    range_reader: RangeReader | None
    release: Callable[[], Awaitable[None]] | None = None


class OpenListFallbackResolver:
    def __init__(self, *, adapter, temp_registry, template_registry: OpenListDynamicTemplateRegistry | None, dynamic_manager=None) -> None:
        self.adapter = adapter
        self.temp_registry = temp_registry
        self.template_registry = template_registry
        self.dynamic_manager = dynamic_manager

    async def resolve_source(self, source: SourceObject) -> OpenListFallbackResult:
        return OpenListFallbackResult(source=source, range_reader=await self.adapter.range_reader_for(source))

    async def resolve_dynamic_share(self, detected: DetectedShare, *, owner_id: str | None = None) -> OpenListFallbackResult:
        if self.dynamic_manager is not None:
            effective_owner_id = owner_id or f"{detected.provider}:{detected.share_id}"
            lease = await maybe_await(self.dynamic_manager.acquire(detected, owner_id=effective_owner_id))
            resource_id = lease.temporary.resource_id
            manager = self.dynamic_manager

            async def _release() -> None:
                await maybe_await(manager.release(resource_id, effective_owner_id))

            return OpenListFallbackResult(source=lease.source, range_reader=lease.range_reader, release=_release)
        if self.template_registry is None:
            raise NetdiskRapidError("OPENLIST_FALLBACK_UNAVAILABLE", "OpenList dynamic template registry is not configured")
        if not self.template_registry.supports(detected.provider):
            raise NetdiskRapidError("OPENLIST_FALLBACK_UNAVAILABLE", f"no OpenList template for {detected.provider}")
        if self.temp_registry is None:
            raise NetdiskRapidError("OPENLIST_FALLBACK_UNAVAILABLE", "OpenList temporary registry is not configured")
        temporary = await maybe_await(self.adapter.api_client.create_temporary_storage(detected))
        self.temp_registry.register(temporary)
        item = await maybe_await(self.adapter.api_client.get_dynamic_share_item(temporary))
        source = self.adapter.source_object_from_item(_dynamic_item_path(item.get("path"), temporary.mount_path), item)
        return OpenListFallbackResult(source=source, range_reader=await self.adapter.range_reader_for(source))

    async def refresh_source_link(self, source: SourceObject) -> OpenListFallbackResult:
        refreshed = await self.adapter.refresh_source(source)
        return OpenListFallbackResult(source=refreshed, range_reader=await self.adapter.range_reader_for(refreshed))


def _dynamic_item_path(value: object, mount_path: object) -> str:
    fallback = mount_path if isinstance(mount_path, str) and mount_path.strip() else "/"
    if not isinstance(value, str) or not value.strip():
        return fallback
    return value
