from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.openlist_capabilities import (
    OpenListCapabilities,
    OpenListCapabilityGateway,
    OpenListProviderCapability,
)

pytestmark = pytest.mark.asyncio


def discovered_ready(checked_at: datetime | None = None) -> OpenListCapabilities:
    return OpenListCapabilities(
        "discovered",
        (OpenListProviderCapability("quark_share", True, True),),
        checked_at or datetime(2026, 7, 12, tzinfo=UTC),
    )


def discovered_unconfigured() -> OpenListCapabilities:
    return OpenListCapabilities(
        "discovered",
        (OpenListProviderCapability("quark_share", False, True, "driver is not configured"),),
        datetime(2026, 7, 12, tzinfo=UTC),
    )


def legacy_capabilities() -> OpenListCapabilities:
    return OpenListCapabilities("legacy_create_probe", (), datetime(2026, 7, 12, tzinfo=UTC))


class FakeCapabilityClient:
    def __init__(self, result: OpenListCapabilities) -> None:
        self.result = result
        self.calls = 0

    async def get_storage_capabilities(self) -> OpenListCapabilities:
        self.calls += 1
        return self.result


class BlockingCapabilityClient(FakeCapabilityClient):
    async def get_storage_capabilities(self) -> OpenListCapabilities:
        self.calls += 1
        await asyncio.sleep(0)
        return self.result


async def test_gateway_caches_for_sixty_seconds_and_refresh_bypasses_cache() -> None:
    now = datetime(2026, 7, 12, tzinfo=UTC)
    current = [now]
    client = FakeCapabilityClient(discovered_ready(now))
    gateway = OpenListCapabilityGateway(client, ttl_seconds=60, clock=lambda: current[0])

    await gateway.get_capabilities()
    await gateway.get_capabilities()
    assert client.calls == 1

    await gateway.get_capabilities(refresh=True)
    assert client.calls == 2

    current[0] = now + timedelta(seconds=61)
    await gateway.get_capabilities()
    assert client.calls == 3


async def test_gateway_rejects_discovered_unconfigured_provider_without_create() -> None:
    gateway = OpenListCapabilityGateway(FakeCapabilityClient(discovered_unconfigured()))

    with pytest.raises(NetdiskRapidError) as exc:
        await gateway.require_temporary_storage("quark_share")

    assert exc.value.code == "OPENLIST_PROVIDER_NOT_CONFIGURED"


async def test_gateway_returns_none_for_legacy_create_probe() -> None:
    gateway = OpenListCapabilityGateway(FakeCapabilityClient(legacy_capabilities()))

    assert await gateway.require_temporary_storage("quark_share") is None


async def test_gateway_merges_concurrent_cache_misses() -> None:
    client = BlockingCapabilityClient(discovered_ready())
    gateway = OpenListCapabilityGateway(client)

    first, second = await asyncio.gather(gateway.get_capabilities(), gateway.get_capabilities())

    assert first == second
    assert client.calls == 1


@pytest.mark.parametrize(
    "capabilities",
    [
        OpenListCapabilities("discovered", (), datetime(2026, 7, 12, tzinfo=UTC)),
        OpenListCapabilities(
            "discovered",
            (OpenListProviderCapability("quark_share", True, False),),
            datetime(2026, 7, 12, tzinfo=UTC),
        ),
    ],
)
async def test_gateway_rejects_missing_or_non_temporary_provider(capabilities: OpenListCapabilities) -> None:
    gateway = OpenListCapabilityGateway(FakeCapabilityClient(capabilities))

    with pytest.raises(NetdiskRapidError) as exc:
        await gateway.require_temporary_storage("quark_share")

    assert exc.value.code == "OPENLIST_PROVIDER_NOT_CONFIGURED"


@pytest.mark.parametrize("provider", ["115_share", "forged_provider"])
async def test_gateway_rejects_non_dynamic_provider_before_client_call(provider: str) -> None:
    client = FakeCapabilityClient(discovered_ready())
    gateway = OpenListCapabilityGateway(client)

    with pytest.raises(NetdiskRapidError) as exc:
        await gateway.require_temporary_storage(provider)

    assert exc.value.code == "SOURCE_UNSUPPORTED_PROVIDER"
    assert client.calls == 0


async def test_gateway_does_not_cache_client_errors() -> None:
    class FlakyClient(FakeCapabilityClient):
        async def get_storage_capabilities(self) -> OpenListCapabilities:
            self.calls += 1
            if self.calls == 1:
                raise NetdiskRapidError("OPENLIST_CAPABILITY_CHECK_FAILED", "offline")
            return self.result

    client = FlakyClient(discovered_ready())
    gateway = OpenListCapabilityGateway(client)

    with pytest.raises(NetdiskRapidError):
        await gateway.get_capabilities()
    assert await gateway.get_capabilities() == discovered_ready()
    assert client.calls == 2


async def test_gateway_merges_concurrent_forced_refreshes() -> None:
    client = BlockingCapabilityClient(discovered_ready())
    gateway = OpenListCapabilityGateway(client)

    first, second = await asyncio.gather(
        gateway.get_capabilities(refresh=True),
        gateway.get_capabilities(refresh=True),
    )

    assert first == second
    assert client.calls == 1


async def test_gateway_derives_quark_ready_from_stock_openlist_storage_in_legacy_mode() -> None:
    class Credentials:
        async def get_quark(self, refresh: bool = False):
            return object()

    gateway = OpenListCapabilityGateway(FakeCapabilityClient(legacy_capabilities()), credential_gateway=Credentials())

    result = await gateway.get_capabilities()

    assert result.mode == "discovered"
    assert result.for_provider("quark_share").ready is True


async def test_gateway_derives_quark_and_uc_independently_in_legacy_mode() -> None:
    class Credentials:
        async def get_quark(self, refresh: bool = False):
            return object()

        async def get_uc(self, refresh: bool = False):
            raise NetdiskRapidError("OPENLIST_QUARK_STORAGE_NOT_CONFIGURED", "请在 OpenList 配置可用的UC网盘存储")

    gateway = OpenListCapabilityGateway(FakeCapabilityClient(legacy_capabilities()), credential_gateway=Credentials())

    result = await gateway.get_capabilities()

    assert result.mode == "discovered"
    assert result.for_provider("quark_share").ready is True
    assert result.for_provider("uc_share").ready is False
    assert result.for_provider("uc_share").message == "请在 OpenList 配置可用的UC网盘存储"


async def test_gateway_derives_123_readiness_from_registered_stock_driver() -> None:
    class Client(FakeCapabilityClient):
        async def list_driver_names(self):
            return ("123PanShare", "Local")

    gateway = OpenListCapabilityGateway(Client(legacy_capabilities()))

    result = await gateway.get_capabilities()

    assert result.mode == "discovered"
    assert result.for_provider("123_share").ready is True


async def test_gateway_reports_123_unconfigured_when_stock_driver_is_absent() -> None:
    class Client(FakeCapabilityClient):
        async def list_driver_names(self):
            return ("Local",)

    gateway = OpenListCapabilityGateway(Client(legacy_capabilities()))

    result = await gateway.get_capabilities()

    capability = result.for_provider("123_share")
    assert capability.ready is False
    assert "123PanShare" in capability.message


async def test_gateway_derives_pikpak_readiness_from_registered_stock_driver() -> None:
    class Client(FakeCapabilityClient):
        async def list_driver_names(self):
            return ("PikPakShare", "Local")

    gateway = OpenListCapabilityGateway(Client(legacy_capabilities()))

    result = await gateway.get_capabilities()

    assert result.mode == "discovered"
    assert result.for_provider("pikpak_share").ready is True


async def test_gateway_explains_share_driver_gaps_without_claiming_baidu_189_or_thunder_ready() -> None:
    class Client(FakeCapabilityClient):
        async def list_driver_names(self):
            return ("BaiduNetdisk", "189pc", "thunder", "Local")

    gateway = OpenListCapabilityGateway(Client(legacy_capabilities()))

    result = await gateway.get_capabilities()

    assert result.for_provider("baidu_share").ready is False
    assert "BDUSS" in result.for_provider("baidu_share").message
    assert result.for_provider("189_share").ready is False
    assert "189Share" in result.for_provider("189_share").message
    assert result.for_provider("thunder_share").ready is False
    assert "ThunderShare" in result.for_provider("thunder_share").message
