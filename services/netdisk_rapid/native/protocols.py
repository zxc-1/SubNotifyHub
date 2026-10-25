from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol

from ports.netdisk_connections import CredentialPayload
from services.netdisk_connections.task_secrets import ShareAccessSecret
from services.netdisk_rapid.execution import StageProgressSink
from services.netdisk_rapid.models import DetectedShare, RapidShareListing, TransferTaskRecord

from .content import ContentHandle, NativeTempResource, ResolvedNativeSource, TargetWriteResult, UploadCheckpoint
from .models import RouteSnapshot, SelectionPreview, SourceLocator, SourceRoot, SourceTreePage


class RouteSnapshotResolver(Protocol):
    async def snapshot_route(
        self,
        *,
        task_id: str,
        provider_id: str,
        requested_source_account_id: str | None,
        requested_target_account_id: str | None,
    ) -> "RouteSnapshot": ...


class NativeProvider(Protocol):
    provider_id: str


class SourceTreeProvider(Protocol):
    provider_id: str

    async def resolve_root(self, share: DetectedShare, *, access_secret: ShareAccessSecret | None) -> SourceRoot: ...

    async def list_share(
        self,
        share: DetectedShare,
        *,
        parent_ref: str | None,
        access_secret: ShareAccessSecret | None,
    ) -> RapidShareListing: ...

    async def preview_selection(
        self,
        share: DetectedShare,
        *,
        entry_refs: tuple[str, ...] | list[str],
        recursive: bool,
        access_secret: ShareAccessSecret | None,
    ) -> SelectionPreview: ...

    async def expand_selection(
        self,
        locator: SourceLocator,
        *,
        cursor: str | None,
        page_size: int,
        access_secret: ShareAccessSecret | None,
    ) -> SourceTreePage: ...


class NativeSourceProvider(Protocol):
    provider_id: str

    async def resolve(
        self,
        task: TransferTaskRecord,
        credential: CredentialPayload | None,
        access_secret: ShareAccessSecret | None,
    ) -> ResolvedNativeSource: ...

    async def refresh_content(
        self,
        source: ResolvedNativeSource,
        credential: CredentialPayload | None,
        access_secret: ShareAccessSecret | None,
    ) -> ContentHandle: ...

    async def cleanup(
        self,
        resource: NativeTempResource,
        credential: CredentialPayload | None,
        access_secret: ShareAccessSecret | None,
    ) -> None: ...


class TargetWriter(Protocol):
    async def rapid(self, source: ResolvedNativeSource, target_cid: str) -> TargetWriteResult: ...

    async def upload(
        self,
        source: ResolvedNativeSource,
        target_cid: str,
        checkpoint: UploadCheckpoint | None,
        progress: StageProgressSink | None,
        *,
        checkpoint_sink: Callable[[UploadCheckpoint], Any],
    ) -> TargetWriteResult: ...

    async def verify(self, result: TargetWriteResult, expected: ResolvedNativeSource) -> bool: ...

    async def cancel(self, checkpoint: UploadCheckpoint) -> None: ...


__all__ = ["NativeProvider", "NativeSourceProvider", "RouteSnapshotResolver", "SourceTreeProvider", "TargetWriter"]
