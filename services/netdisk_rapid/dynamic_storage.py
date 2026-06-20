from __future__ import annotations

import asyncio
import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Iterable, Protocol

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import DetectedShare, RangeReader, SourceObject, TemporaryResourceRecord

_SUPPORTED_DYNAMIC_PROVIDERS = frozenset(
    {
        "quark_share",
        "uc_share",
        "baidu_share",
        "123_share",
        "189_share",
        "thunder_share",
        "pikpak_share",
    }
)
_NOT_FOUND_CODES = {"OPENLIST_STORAGE_NOT_FOUND", "OPENLIST_NOT_FOUND", "SOURCE_LINK_NOT_FOUND"}


class DynamicOpenListAdapter(Protocol):
    async def create_temporary_storage(self, detected: DetectedShare) -> TemporaryResourceRecord: ...

    async def get_dynamic_share_item(self, temporary: TemporaryResourceRecord) -> dict[str, object]: ...

    async def delete_temporary_storage(self, temporary: TemporaryResourceRecord) -> None: ...

    def source_object_from_item(self, path: str, item: dict[str, object]) -> SourceObject: ...

    async def range_reader_for(self, source: SourceObject) -> RangeReader | None: ...


@dataclass(frozen=True)
class OpenListDynamicTemplate:
    provider: str
    template_id: str
    template_version: str

    def __post_init__(self) -> None:
        validate_dynamic_provider_names([self.provider])
        if not _required_template_text(self.template_id):
            raise NetdiskRapidError("OPENLIST_DYNAMIC_TEMPLATE_INVALID", "template_id is required")
        if not _required_template_text(self.template_version):
            raise NetdiskRapidError("OPENLIST_DYNAMIC_TEMPLATE_INVALID", "template_version is required")

    def resource_id_for(self, detected: DetectedShare) -> str:
        share_id_hash = hashlib.sha256(detected.share_id.encode("utf-8")).hexdigest()[:24]
        return f"openlist-dynamic:{self.provider}:{share_id_hash}:{self.template_id}:{self.template_version}"


class OpenListDynamicTemplateRegistry:
    def __init__(self, templates: Iterable[OpenListDynamicTemplate | str] | None = None, supported_providers: Iterable[str] | None = None) -> None:
        self._templates: dict[str, OpenListDynamicTemplate] = {}
        for template in templates or ():
            if isinstance(template, OpenListDynamicTemplate):
                self._templates[template.provider] = template
            else:
                provider = validate_dynamic_provider_names([template])[0]
                self._templates[provider] = OpenListDynamicTemplate(provider=provider, template_id=provider, template_version="v1")
        for provider in validate_dynamic_provider_names(supported_providers or ()):  # compatibility constructor path
            self._templates.setdefault(provider, OpenListDynamicTemplate(provider=provider, template_id=provider, template_version="v1"))

    @classmethod
    def from_provider_names(cls, providers: Iterable[str]) -> OpenListDynamicTemplateRegistry:
        return cls(supported_providers=providers)

    def supports(self, provider: str) -> bool:
        return provider in self._templates

    def require(self, provider: str) -> OpenListDynamicTemplate:
        try:
            return self._templates[provider]
        except KeyError as exc:
            raise NetdiskRapidError("OPENLIST_FALLBACK_UNAVAILABLE", f"no OpenList template for {provider}") from exc


@dataclass(frozen=True)
class DynamicOpenListStorageLease:
    temporary: TemporaryResourceRecord
    source: SourceObject
    range_reader: RangeReader | None


class DynamicOpenListStorageManager:
    def __init__(
        self,
        *,
        store,
        adapter: DynamicOpenListAdapter,
        template_registry: OpenListDynamicTemplateRegistry,
        ttl_seconds: int,
        owner_lease_seconds: int | None = None,
    ) -> None:
        self.store = store
        self.adapter = adapter
        self.template_registry = template_registry
        self.ttl_seconds = max(60, _positive_int(ttl_seconds, default=60))
        lease_seconds = owner_lease_seconds if owner_lease_seconds is not None else self.ttl_seconds
        self.owner_lease_seconds = max(60, _positive_int(lease_seconds, default=self.ttl_seconds))
        self._locks: dict[str, asyncio.Lock] = {}

    async def acquire(self, detected: DetectedShare, *, owner_id: str) -> DynamicOpenListStorageLease:
        template = self.template_registry.require(detected.provider)
        resource_id = template.resource_id_for(detected)
        now = datetime.now(UTC)
        async with self._resource_lock(resource_id):
            current = await self.store.get_temp_resource(resource_id)
            if current is None or current.expires_at <= now:
                current = await self._create_storage_record(detected, template, resource_id, now)
                current = await self.store.upsert_temp_resource(current)
            await self.store.acquire_temp_resource(resource_id, owner_id, now + timedelta(seconds=self.owner_lease_seconds))
        item = await self._get_dynamic_item(current)
        source = self.adapter.source_object_from_item(_item_path(item, current), item)
        return DynamicOpenListStorageLease(current, source, await maybe_await(self.adapter.range_reader_for(source)))

    def _resource_lock(self, resource_id: str) -> asyncio.Lock:
        lock = self._locks.get(resource_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[resource_id] = lock
        return lock

    async def release(self, resource_id: str, owner_id: str) -> None:
        await self.store.release_temp_resource_owner(resource_id, owner_id)

    async def renew(self, resource_id: str, owner_id: str) -> None:
        await self.store.renew_temp_resource_owner(resource_id, owner_id, datetime.now(UTC) + timedelta(seconds=self.owner_lease_seconds))

    async def _create_storage_record(
        self,
        detected: DetectedShare,
        template: OpenListDynamicTemplate,
        resource_id: str,
        now: datetime,
    ) -> TemporaryResourceRecord:
        try:
            created = await maybe_await(self.adapter.create_temporary_storage(detected))
        except NetdiskRapidError:
            raise
        except (AttributeError, OSError, RuntimeError, TypeError, ValueError) as exc:
            raise NetdiskRapidError("OPENLIST_DYNAMIC_STORAGE_CREATE_FAILED", str(exc)) from exc
        return TemporaryResourceRecord(
            resource_id=resource_id,
            resource_type="openlist_storage",
            provider=detected.provider,
            mount_path=_path_text(created.mount_path),
            file_id=_path_text(created.resource_id),
            source_identity=f"{detected.provider}:{template.resource_id_for(detected)}",
            expires_at=now + timedelta(seconds=self.ttl_seconds),
            cleanup_status="pending",
        )

    async def _get_dynamic_item(self, current: TemporaryResourceRecord) -> dict[str, object]:
        try:
            item = await maybe_await(self.adapter.get_dynamic_share_item(current))
        except NetdiskRapidError:
            raise
        except (AttributeError, OSError, RuntimeError, TypeError, ValueError) as exc:
            raise NetdiskRapidError("OPENLIST_DYNAMIC_STORAGE_CREATE_FAILED", str(exc)) from exc
        if not isinstance(item, dict):
            raise NetdiskRapidError("OPENLIST_RESPONSE_INVALID", "OpenList dynamic item response is invalid")
        return item


class TempResourceCleanupService:
    def __init__(self, *, store, adapter: DynamicOpenListAdapter, batch_size: int) -> None:
        self.store = store
        self.adapter = adapter
        self.batch_size = _positive_int(batch_size, default=1)

    async def run_once(self, now: datetime | None = None) -> int:
        now = now or datetime.now(UTC)
        due = await self.store.list_due_temp_resources(now, limit=self.batch_size)
        cleaned = 0
        for resource in due:
            try:
                await maybe_await(self.adapter.delete_temporary_storage(resource))
            except NetdiskRapidError as exc:
                if exc.code in _NOT_FOUND_CODES:
                    await self.store.mark_temp_cleanup_done(resource.resource_id)
                    cleaned += 1
                    continue
                await self.store.mark_temp_cleanup_failed(resource.resource_id, str(exc))
                continue
            except (AttributeError, OSError, RuntimeError, TypeError, ValueError) as exc:
                await self.store.mark_temp_cleanup_failed(resource.resource_id, str(exc))
                continue
            await self.store.mark_temp_cleanup_done(resource.resource_id)
            cleaned += 1
        return cleaned


def validate_dynamic_provider_names(providers: Iterable[str]) -> tuple[str, ...]:
    if isinstance(providers, str):
        providers = (providers,)
    result: list[str] = []
    for item in providers:
        provider = str(item or "").strip()
        if not provider:
            continue
        if provider not in _SUPPORTED_DYNAMIC_PROVIDERS:
            raise NetdiskRapidError("OPENLIST_DYNAMIC_PROVIDER_INVALID", f"unsupported OpenList dynamic provider: {provider}")
        if provider not in result:
            result.append(provider)
    return tuple(result)


def _item_path(item: dict[str, object], current: TemporaryResourceRecord) -> str:
    return _path_text(item.get("path")) or _path_text(current.mount_path) or "/"


def _path_text(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None


def _required_template_text(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None


def _positive_int(value: object, *, default: int) -> int:
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return default
