from __future__ import annotations

import posixpath
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import (
    OpenListInput,
    RangeReader,
    ShareInput,
    SourceCapability,
    SourceDisposition,
    SourceObject,
    SourceStage,
    TransferTaskPatch,
    TransferTaskRecord,
)


@dataclass(frozen=True, slots=True)
class ResolvedOpenListSource:
    source: SourceObject
    range_reader: RangeReader | None
    disposition: SourceDisposition
    resource_id: str | None = None
    release: Callable[[], Awaitable[None]] | None = None
    lifecycle_version: int | None = None


class OpenListSourceResolver:
    def __init__(
        self,
        *,
        store: Any,
        detector: Any,
        openlist_adapter: Any,
        fallback_resolver: Any,
        capability_gateway: Any,
    ) -> None:
        self._store = store
        self._detector = detector
        self._openlist_adapter = openlist_adapter
        self._fallback_resolver = fallback_resolver
        self._capability_gateway = capability_gateway

    async def resolve(self, record: TransferTaskRecord) -> ResolvedOpenListSource:
        if record.source_disposition is not None and record.openlist_transfer_source_path:
            resolved, resource = await self._restore(record)
            return await self._finish(record, resolved, resource=resource)
        if record.source_type == "share_url":
            provider_hint = record.provider if record.provider != "unknown" else None
            detected = await maybe_await(self._detector.detect(ShareInput(record.source_path, record.source_password, provider_hint)))
            if detected.root_entry_ref is not None:
                raise NetdiskRapidError("SHARE_READONLY_LISTING_UNAVAILABLE", "scoped share directories require a native source provider")
            fallback = await maybe_await(self._fallback_resolver.resolve_dynamic_share(detected, owner_id=record.task_id))
            try:
                resolved, resource = await self._from_managed_fallback(record, fallback)
                return await self._finish(record, resolved, detected=detected, resource=resource)
            except BaseException as exc:
                try:
                    await self._release_failed_fallback(fallback, record.task_id)
                except BaseException as cleanup_exc:
                    exc.add_note(f"fallback cleanup also failed: {type(cleanup_exc).__name__}")
                raise
        if record.source_type in {"openlist_path", "dynamic_share"}:
            openlist_input = OpenListInput("path", record.source_path, None, None, None)
        elif record.source_type == "openlist_share":
            openlist_input = OpenListInput(
                "share",
                record.source_path,
                record.source_share_id,
                record.source_password,
                record.provider,
            )
        else:
            raise NetdiskRapidError("SOURCE_TYPE_UNSUPPORTED", f"unsupported OpenList source type: {record.source_type}")
        source = await maybe_await(self._openlist_adapter.object_for_input(openlist_input))
        fallback = await maybe_await(self._fallback_resolver.resolve_source(source))
        disposition, resource_id, resource = await self._classify_existing(record, fallback.source.path)
        resolved = ResolvedOpenListSource(
            source=self._file_source(fallback.source),
            range_reader=fallback.range_reader,
            disposition=disposition,
            resource_id=resource_id,
            release=getattr(fallback, "release", None),
            lifecycle_version=(resource.lifecycle_version if resource is not None else None),
        )
        return await self._finish(record, resolved, resource=resource)

    async def _restore(self, record: TransferTaskRecord) -> tuple[ResolvedOpenListSource, Any | None]:
        path = self._file_path(record.openlist_transfer_source_path)
        disposition, resource_id, resource = await self._classify_existing(record, path)
        if record.openlist_transfer_task_id is not None:
            source = SourceObject(
                provider=record.provider,
                identity=record.source_identity,
                path=path,
                name=posixpath.basename(path),
                size=max(0, int(record.total_bytes)),
                is_dir=False,
                capability=SourceCapability(),
            )
            return ResolvedOpenListSource(source, None, disposition, resource_id, None, resource.lifecycle_version if resource is not None else None), resource
        source = await maybe_await(self._openlist_adapter.object_for_input(OpenListInput("path", path, None, None, None)))
        fallback = await maybe_await(self._fallback_resolver.resolve_source(source))
        return (
            ResolvedOpenListSource(
                self._file_source(fallback.source),
                fallback.range_reader,
                disposition,
                resource_id,
                getattr(fallback, "release", None),
                resource.lifecycle_version if resource is not None else None,
            ),
            resource,
        )

    async def _from_managed_fallback(self, record: TransferTaskRecord, fallback: Any) -> tuple[ResolvedOpenListSource, Any]:
        resource_id = self._resource_id(getattr(fallback, "resource_id", None))
        source = self._file_source(fallback.source)
        resource = await maybe_await(self._store.get_temp_resource(resource_id))
        fallback_version = _legacy_lifecycle_version(getattr(fallback, "lifecycle_version", None))
        if resource is None or resource.lifecycle_version != fallback_version:
            self._not_owned("fallback managed resource lifecycle does not match")
        disposition = await self._managed_disposition(record, resource_id, resource, source.path)
        return (
            ResolvedOpenListSource(
                source,
                fallback.range_reader,
                disposition,
                resource_id,
                getattr(fallback, "release", None),
                fallback_version,
            ),
            resource,
        )

    async def _release_failed_fallback(self, fallback: Any, owner_id: str) -> None:
        try:
            release = getattr(fallback, "release", None)
            if release is not None:
                await maybe_await(release())
        finally:
            resource_id = getattr(fallback, "resource_id", None)
            if isinstance(resource_id, str) and resource_id.strip():
                version = getattr(fallback, "lifecycle_version", None)
                expected_version = version if isinstance(version, int) and not isinstance(version, bool) else 0
                await maybe_await(self._store.release_temp_resource_owner(resource_id.strip(), owner_id, expected_version))

    async def _classify_existing(
        self,
        record: TransferTaskRecord,
        source_path: str,
    ) -> tuple[SourceDisposition, str | None, Any | None]:
        resource_value = record.source_temp_resource_id or record.owned_temp_resource_id
        if resource_value is None:
            if record.source_disposition in {
                SourceDisposition.OWNED_TEMPORARY,
                SourceDisposition.TEMPORARY_READONLY_MOUNT,
            }:
                self._not_owned("managed OpenList source resource identity is missing")
            return SourceDisposition.PERSISTENT_PATH, None, None
        resource_id = self._resource_id(resource_value)
        resource = await maybe_await(self._store.get_temp_resource(resource_id))
        if resource is None or _legacy_lifecycle_version(record.source_temp_resource_version) != resource.lifecycle_version:
            self._not_owned("persisted managed resource lifecycle does not match")
        disposition = await self._managed_disposition(record, resource_id, resource, source_path)
        if record.owned_temp_resource_id and disposition is not SourceDisposition.OWNED_TEMPORARY:
            self._not_owned("claimed owned OpenList source is not a provider saved resource")
        if record.source_disposition is not None and record.source_disposition is not disposition:
            self._not_owned("persisted OpenList source disposition does not match its resource")
        return disposition, resource_id, resource

    def provider_for(
        self,
        record: TransferTaskRecord,
        *,
        detected: Any | None = None,
        resource: Any | None = None,
    ) -> str:
        if detected is not None:
            return str(detected.provider)
        persisted = str(record.provider or "").strip()
        if persisted not in {"", "unknown", "openlist"}:
            return persisted
        if record.source_type == "share_url":
            provider_hint = persisted if persisted not in {"", "unknown"} else None
            result = self._detector.detect(ShareInput(record.source_path, record.source_password, provider_hint))
            return str(result.provider)
        if resource is not None and (record.source_temp_resource_id or record.owned_temp_resource_id):
            resource_provider = str(getattr(resource, "provider", "") or "").strip()
            if resource_provider:
                return resource_provider
        return "openlist"

    async def _finish(
        self,
        record: TransferTaskRecord,
        resolved: ResolvedOpenListSource,
        *,
        detected: Any | None = None,
        resource: Any | None = None,
    ) -> ResolvedOpenListSource:
        provider = self.provider_for(record, detected=detected, resource=resource)
        if provider != "openlist":
            await maybe_await(self._capability_gateway.require_source_ready(provider, resolved.source.path))
        await self._persist(record, resolved, provider=provider)
        return resolved

    async def _managed_disposition(
        self,
        record: TransferTaskRecord,
        resource_id: str,
        resource: Any,
        source_path: str,
    ) -> SourceDisposition:
        now = datetime.now(UTC)
        if resource is None or resource.expires_at <= now or resource.cleanup_status == "done":
            self._not_owned("managed OpenList source resource is unavailable")
        bound_resource_id = record.source_temp_resource_id or record.owned_temp_resource_id
        if bound_resource_id is not None:
            expected_version = _legacy_lifecycle_version(record.source_temp_resource_version)
            if resource.lifecycle_version != expected_version:
                self._not_owned("persisted managed resource lifecycle does not match")
        mount_path = self._directory_path(resource.mount_path)
        path = self._file_path(source_path)
        if not path.startswith(f"{mount_path}/"):
            self._not_owned("OpenList source is outside its managed resource")
        active = await maybe_await(self._store.has_active_temp_resource_owner(resource_id, record.task_id, now))
        if active is not True:
            self._not_owned("task does not hold the managed OpenList source lease")
        if resource.resource_type == "provider_saved_share":
            return SourceDisposition.OWNED_TEMPORARY
        if resource.resource_type == "openlist_storage":
            return SourceDisposition.TEMPORARY_READONLY_MOUNT
        self._not_owned("temporary resource type cannot be used as an OpenList transfer source")

    async def _persist(
        self,
        record: TransferTaskRecord,
        resolved: ResolvedOpenListSource,
        *,
        provider: str,
    ) -> None:
        await maybe_await(
            self._store.update_task(
                record.task_id,
                TransferTaskPatch(
                    provider=provider,
                    source_stage=SourceStage.OPENLIST,
                    total_bytes=max(0, int(resolved.source.size)),
                    source_disposition=resolved.disposition,
                    source_temp_resource_id=resolved.resource_id,
                    source_temp_resource_version=resolved.lifecycle_version,
                    owned_temp_resource_id=(resolved.resource_id if resolved.disposition is SourceDisposition.OWNED_TEMPORARY else None),
                    openlist_transfer_source_path=resolved.source.path,
                ),
            )
        )

    @staticmethod
    def _file_source(source: SourceObject) -> SourceObject:
        if source.is_dir:
            raise NetdiskRapidError("SOURCE_IS_DIRECTORY", "OpenList source must be a file")
        OpenListSourceResolver._file_path(source.path)
        return source

    @staticmethod
    def _resource_id(value: object) -> str:
        if not isinstance(value, str) or not value.strip():
            OpenListSourceResolver._not_owned("managed OpenList source resource identity is missing")
        return value.strip()

    @staticmethod
    def _file_path(value: object) -> str:
        return OpenListSourceResolver._absolute_path(value, allow_root=False)

    @staticmethod
    def _directory_path(value: object) -> str:
        return OpenListSourceResolver._absolute_path(value, allow_root=False)

    @staticmethod
    def _absolute_path(value: object, *, allow_root: bool) -> str:
        if not isinstance(value, str) or not value or value != value.strip() or not value.startswith("/"):
            OpenListSourceResolver._not_owned("managed OpenList source path is invalid")
        if value == "/":
            if allow_root:
                return value
            OpenListSourceResolver._not_owned("managed OpenList source path is invalid")
        if value.endswith("/") or "\\" in value:
            OpenListSourceResolver._not_owned("managed OpenList source path is invalid")
        segments = value.split("/")[1:]
        if any(segment in {"", ".", ".."} for segment in segments) or posixpath.normpath(value) != value:
            OpenListSourceResolver._not_owned("managed OpenList source path is invalid")
        return value

    @staticmethod
    def _not_owned(message: str) -> None:
        raise NetdiskRapidError("OPENLIST_TRANSFER_SOURCE_NOT_OWNED", message)


def _legacy_lifecycle_version(value: int | None) -> int:
    if value is None:
        return 0
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise NetdiskRapidError("OPENLIST_TRANSFER_SOURCE_NOT_OWNED", "managed resource lifecycle version is invalid")
    return value
