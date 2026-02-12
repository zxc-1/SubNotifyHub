from __future__ import annotations

"""Protocol contracts for cross-layer typing.

This module improves maintainability without introducing reverse dependencies.
Protocols here are intentionally minimal (only what callers rely on).

They live under ports/ so deeper layers can depend on them safely.
"""

from typing import Any, Protocol, runtime_checkable

from ports.http_client import AsyncHttpClient
from ports.share115 import Share115Gateway
from ports.share_resolver_repo import ShareResolverRepo
from ports.tmdb import TmdbGateway
from ports.tmdb_matcher import TmdbMatcher
from ports.worker import EnqueueResult

from core.storage import BlobStore, KVStore


@runtime_checkable
class PosterCachePort(Protocol):
    async def ensure_web_cover(self, content: Any) -> None: ...


@runtime_checkable
class RecentStorePort(Protocol):
    def append(self, item: Any) -> None: ...
    def list_recent(self, limit: int) -> list[Any]: ...


@runtime_checkable
class DeduperPort(Protocol):
    """Minimal deduper contract used across layers.

    Prefer the 2-step API (check then mark) so callers can avoid marking when
    the enqueue/send operation fails (e.g., queue full).
    """

    def is_duplicate(self, key: str) -> bool: ...
    def mark(self, key: str) -> None: ...

    # Backward-compatible helper (some older callers still use it).
    def seen_recently(self, key: str) -> bool: ...


@runtime_checkable
class NotifierPort(Protocol):
    async def send(self, payload: Any) -> None: ...


@runtime_checkable
class WorkerPort(Protocol):
    async def start(self) -> None: ...
    async def stop(self) -> None: ...
    async def enqueue(self, payload: object) -> EnqueueResult: ...


@runtime_checkable
class ShareResolverRepoPort(Protocol):
    """Marker protocol for share resolver repository adapters."""


@runtime_checkable
class AppContextPort(Protocol):
    poster_cache: PosterCachePort
    recent_store: RecentStorePort
    deduper: DeduperPort
    notifier: NotifierPort
    notifier_worker: WorkerPort
    share_resolver_repo: ShareResolverRepo | None
    http_client: AsyncHttpClient | None
    tmdb_gateway: TmdbGateway | None
    tmdb_matcher: TmdbMatcher | None
    share115_gateway: Share115Gateway | None
    kv_store: KVStore
    blob_store: BlobStore
