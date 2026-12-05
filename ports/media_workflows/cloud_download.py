"""Submission and verification of potentially multi-file cloud downloads."""

from collections.abc import Mapping
from typing import Protocol

from domain.media_workflows.acquisition import CloudDownloadReceipt, CloudDownloadRequest

from .drive import MediaDrivePort


class CloudDownloadPort(Protocol):
    async def ensure_submitted(self, request: CloudDownloadRequest) -> CloudDownloadReceipt: ...

    async def reconcile(self, operation_key: str) -> CloudDownloadReceipt: ...


class OfflineDrive(MediaDrivePort, Protocol):
    """An account drive that also accepts magnet links into its offline download queue."""

    async def offline_submit(self, binding_id: str, magnet: str, parent_id: str) -> None: ...
    async def offline_page(self, binding_id: str, page: int) -> Mapping: ...
