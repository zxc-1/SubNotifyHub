from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Callable, Protocol

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.openlist_client import OpenListStorageView


class OpenListStorageClient(Protocol):
    async def list_storages(self) -> tuple[OpenListStorageView, ...]: ...

    async def get_storage(self, storage_id: int) -> dict[str, object]: ...


@dataclass(frozen=True, slots=True)
class QuarkStorageCredential:
    storage_id: int
    mount_path: str
    cookie: str = field(repr=False)


class OpenListStorageCredentialGateway:
    def __init__(
        self,
        client: OpenListStorageClient,
        *,
        ttl_seconds: int = 60,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.client = client
        self.ttl_seconds = max(1, int(ttl_seconds))
        self.clock = clock or (lambda: datetime.now(UTC))
        self._cached: QuarkStorageCredential | None = None
        self._expires_at: datetime | None = None
        self._lock = asyncio.Lock()

    async def get_quark(self, refresh: bool = False) -> QuarkStorageCredential:
        now = self.clock()
        if not refresh and self._cached is not None and self._expires_at is not None and now < self._expires_at:
            return self._cached
        async with self._lock:
            now = self.clock()
            if not refresh and self._cached is not None and self._expires_at is not None and now < self._expires_at:
                return self._cached
            credential = await self._load_quark()
            self._cached = credential
            self._expires_at = now + timedelta(seconds=self.ttl_seconds)
            return credential

    async def _load_quark(self) -> QuarkStorageCredential:
        storages = await self.client.list_storages()
        storage = next((item for item in storages if item.driver == "Quark" and item.status == "work"), None)
        if storage is None:
            raise NetdiskRapidError("OPENLIST_QUARK_STORAGE_NOT_CONFIGURED", "请在 OpenList 配置可用的夸克网盘存储")
        detail = await self.client.get_storage(storage.id)
        addition = detail.get("addition")
        if not isinstance(addition, str) or not addition.strip():
            raise self._credential_error()
        try:
            parsed = json.loads(addition)
        except json.JSONDecodeError as exc:
            raise self._credential_error() from exc
        if not isinstance(parsed, dict):
            raise self._credential_error()
        cookie = parsed.get("cookie")
        if not isinstance(cookie, str) or not cookie.strip():
            raise self._credential_error()
        return QuarkStorageCredential(storage.id, storage.mount_path, cookie.strip())

    def _credential_error(self) -> NetdiskRapidError:
        return NetdiskRapidError("OPENLIST_QUARK_CREDENTIAL_INVALID", "OpenList 夸克存储凭据不可用，请重新保存该存储配置")
