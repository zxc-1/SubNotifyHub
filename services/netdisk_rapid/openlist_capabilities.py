from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Callable, Literal, Protocol

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.openlist_stock_share import stock_share_driver_specs
from services.netdisk_rapid.provider_registry import dynamic_openlist_provider_specs, require_dynamic_openlist_provider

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


class OpenListCapabilityClient(Protocol):
    async def get_storage_capabilities(self) -> OpenListCapabilities:
        raise NotImplementedError


class OpenListCapabilityGateway:
    def __init__(
        self,
        client: OpenListCapabilityClient,
        *,
        ttl_seconds: int = 60,
        clock: Callable[[], datetime] | None = None,
        credential_gateway: object | None = None,
    ) -> None:
        self.client = client
        self.credential_gateway = credential_gateway
        self.ttl_seconds = max(1, int(ttl_seconds))
        self.clock = clock or (lambda: datetime.now(UTC))
        self._cached: OpenListCapabilities | None = None
        self._expires_at: datetime | None = None
        self._generation = 0
        self._lock = asyncio.Lock()

    async def get_capabilities(self, refresh: bool = False) -> OpenListCapabilities:
        requested_generation = self._generation
        now = self.clock()
        if not refresh and self._cached is not None and self._expires_at is not None and now < self._expires_at:
            return self._cached
        async with self._lock:
            now = self.clock()
            if self._cached is not None:
                if refresh and self._generation != requested_generation:
                    return self._cached
                if not refresh and self._expires_at is not None and now < self._expires_at:
                    return self._cached
            result = await self.client.get_storage_capabilities()
            result = await self._derive_legacy_capabilities(result, refresh=refresh)
            self._cached = result
            self._expires_at = now + timedelta(seconds=self.ttl_seconds)
            self._generation += 1
            return result

    async def _derive_legacy_capabilities(self, result: OpenListCapabilities, *, refresh: bool) -> OpenListCapabilities:
        if result.mode != "legacy_create_probe":
            return result
        storage_lister = getattr(self.client, "list_storages", None)
        driver_loader = getattr(self.client, "list_driver_names", None)
        if storage_lister is None or driver_loader is None:
            # 无法推导（旧客户端/测试桩缺 lister）→ 保持 legacy，首次任务时按需验证。
            return result
        working_drivers = {storage.driver for storage in await storage_lister() if storage.status == "work"}
        driver_names = set(await driver_loader())
        share_drivers = {spec.provider: spec.driver for spec in stock_share_driver_specs()}
        capabilities: list[OpenListProviderCapability] = []
        for spec in dynamic_openlist_provider_specs():
            if spec.stock_share_kind == "unsupported":
                # 此版无分享驱动 → 恒不支持（temporary_storage=False），配账号也无效。
                capabilities.append(OpenListProviderCapability(spec.name, False, False, spec.unsupported_reason))
            elif spec.stock_share_kind == "account":
                # 账号型（夸克/UC）：list_storages 有对应账号存储且 status=work → 可用。
                configured = spec.openlist_account_driver in working_drivers
                message = None if configured else f"请在 OpenList 添加并启用「{spec.display_name}」网盘账号存储"
                capabilities.append(OpenListProviderCapability(spec.name, configured, True, message))
            elif spec.stock_share_kind == "account_backed_share_driver":
                # 阿里：源用分享驱动、凭证用账号驱动。temporary_storage=分享驱动是否注册；
                # configured=账号存储是否挂载（可用还需账号提供 refresh_token）。
                share_driver = share_drivers.get(spec.name)
                temporary_storage = share_driver is not None and share_driver in driver_names
                if not temporary_storage:
                    message = f"此版 OpenList 无 {share_driver or spec.name} 分享驱动，无法秒传{spec.display_name}分享"
                    capabilities.append(OpenListProviderCapability(spec.name, False, False, message))
                    continue
                configured = spec.openlist_account_driver in working_drivers
                message = None if configured else f"请在 OpenList 添加并启用「{spec.display_name}」网盘账号存储"
                capabilities.append(OpenListProviderCapability(spec.name, configured, True, message))
            else:
                # 分享驱动型（123/PikPak）：分享驱动注册即可用，无需账号。
                share_driver = share_drivers.get(spec.name)
                configured = share_driver is not None and share_driver in driver_names
                message = "分享驱动就绪，无需额外账号" if configured else f"OpenList 未注册 {share_driver or spec.name} 分享驱动"
                capabilities.append(OpenListProviderCapability(spec.name, configured, True, message))
        return OpenListCapabilities("discovered", tuple(capabilities), result.checked_at)

    async def require_temporary_storage(self, provider: str) -> OpenListProviderCapability | None:
        spec = require_dynamic_openlist_provider(provider)
        capabilities = await self.get_capabilities()
        if capabilities.mode == "legacy_create_probe":
            return None
        item = capabilities.for_provider(spec.name)
        if item is None or not item.configured or not item.temporary_storage:
            message = item.message if item is not None and item.message else f"请在 OpenList 配置 {spec.display_name} 驱动"
            raise NetdiskRapidError("OPENLIST_PROVIDER_NOT_CONFIGURED", message)
        return item
