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
        self._cached: dict[str, QuarkStorageCredential] = {}
        self._expires_at: dict[str, datetime] = {}
        self._lock = asyncio.Lock()

    async def get_quark(self, refresh: bool = False) -> QuarkStorageCredential:
        return await self._get_provider("Quark", "夸克", refresh=refresh)

    async def get_uc(self, refresh: bool = False) -> QuarkStorageCredential:
        return await self._get_provider("UC", "UC", refresh=refresh)

    async def _get_provider(self, driver: str, display_name: str, *, refresh: bool) -> QuarkStorageCredential:
        now = self.clock()
        cached = self._cached.get(driver)
        expires_at = self._expires_at.get(driver)
        if not refresh and cached is not None and expires_at is not None and now < expires_at:
            return cached
        async with self._lock:
            now = self.clock()
            cached = self._cached.get(driver)
            expires_at = self._expires_at.get(driver)
            if not refresh and cached is not None and expires_at is not None and now < expires_at:
                return cached
            credential = await self._load_provider(driver, display_name)
            self._cached[driver] = credential
            self._expires_at[driver] = now + timedelta(seconds=self.ttl_seconds)
            return credential

    async def _load_provider(self, driver: str, display_name: str) -> QuarkStorageCredential:
        storages = await self.client.list_storages()
        storage = next((item for item in storages if item.driver == driver and item.status == "work"), None)
        if storage is None:
            raise NetdiskRapidError("OPENLIST_QUARK_STORAGE_NOT_CONFIGURED", f"请在 OpenList 配置可用的{display_name}网盘存储")
        detail = await self.client.get_storage(storage.id)
        addition = detail.get("addition")
        if not isinstance(addition, str) or not addition.strip():
            raise self._credential_error(display_name)
        try:
            parsed = json.loads(addition)
        except json.JSONDecodeError as exc:
            raise self._credential_error(display_name) from exc
        if not isinstance(parsed, dict):
            raise self._credential_error(display_name)
        cookie = parsed.get("cookie")
        if not isinstance(cookie, str) or not cookie.strip():
            raise self._credential_error(display_name)
        return QuarkStorageCredential(storage.id, storage.mount_path, cookie.strip())

    def _credential_error(self, display_name: str) -> NetdiskRapidError:
        return NetdiskRapidError("OPENLIST_QUARK_CREDENTIAL_INVALID", f"OpenList {display_name}存储凭据不可用，请重新保存该存储配置")
