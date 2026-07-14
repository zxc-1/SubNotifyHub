from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Callable, Literal, Protocol

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.openlist_stock_share import stock_share_driver_specs
from services.netdisk_rapid.provider_registry import require_dynamic_openlist_provider

CapabilityMode = Literal["discovered", "legacy_create_probe"]

_STOCK_SHARE_GAPS = (
    (
        "baidu_share",
        "当前 stock OpenList 没有 BaiduShare；百度公开分享需要 BDUSS/bdstoken Web 会话，现有 BaiduNetdisk OAuth storage 不足",
    ),
    ("189_share", "当前 stock OpenList 未提供 189Share 驱动（只有天翼账号驱动）"),
    ("thunder_share", "当前 stock OpenList 未提供 ThunderShare 驱动（只有迅雷账号驱动）"),
)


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
        capabilities: list[OpenListProviderCapability] = []
        has_capability_source = False
        if self.credential_gateway is not None:
            has_capability_source = True
            providers = (
                ("quark_share", "get_quark", "夸克"),
                ("uc_share", "get_uc", "UC"),
            )
            for provider, method_name, display_name in providers:
                loader = getattr(self.credential_gateway, method_name, None)
                if loader is None:
                    capabilities.append(OpenListProviderCapability(provider, False, True, f"请在 OpenList 配置可用的{display_name}网盘存储"))
                    continue
                try:
                    await loader(refresh=refresh)
                except NetdiskRapidError as exc:
                    if exc.code not in {"OPENLIST_QUARK_STORAGE_NOT_CONFIGURED", "OPENLIST_QUARK_CREDENTIAL_INVALID"}:
                        raise
                    capabilities.append(OpenListProviderCapability(provider, False, True, exc.message))
                else:
                    capabilities.append(OpenListProviderCapability(provider, True, True))
        driver_loader = getattr(self.client, "list_driver_names", None)
        if driver_loader is not None:
            has_capability_source = True
            driver_names = set(await driver_loader())
            for spec in stock_share_driver_specs():
                configured = spec.driver in driver_names
                message = None if configured else f"OpenList 未注册 {spec.driver} 驱动"
                capabilities.append(OpenListProviderCapability(spec.provider, configured, True, message))
        if has_capability_source:
            capabilities.extend(OpenListProviderCapability(provider, False, True, message) for provider, message in _STOCK_SHARE_GAPS)
        if not capabilities:
            return result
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
