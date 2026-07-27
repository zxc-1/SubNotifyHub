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
from services.netdisk_rapid.openlist_client import OpenListStorageView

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
    assert "PowerList" in exc.value.message
    assert "OpenList" not in exc.value.message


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


def _storage(driver: str, *, status: str = "work") -> OpenListStorageView:
    return OpenListStorageView(1, driver, f"/{driver}", status)


class LegacyDeriveClient(FakeCapabilityClient):
    """stock legacy 客户端桩：按 list_storages（账号型）+ list_driver_names（分享驱动型）分派。"""

    def __init__(
        self,
        result: OpenListCapabilities,
        *,
        storages: tuple[OpenListStorageView, ...] = (),
        drivers: tuple[str, ...] = (),
    ) -> None:
        super().__init__(result)
        self._storages = storages
        self._drivers = drivers
        self.list_storages_calls = 0
        self.list_driver_names_calls = 0

    async def list_storages(self) -> tuple[OpenListStorageView, ...]:
        self.list_storages_calls += 1
        return self._storages

    async def list_driver_names(self) -> tuple[str, ...]:
        self.list_driver_names_calls += 1
        return self._drivers


async def test_gateway_derives_account_provider_ready_from_working_storage_in_legacy_mode() -> None:
    client = LegacyDeriveClient(legacy_capabilities(), storages=(_storage("Quark"),))
    gateway = OpenListCapabilityGateway(client)

    result = await gateway.get_capabilities()

    assert result.mode == "discovered"
    assert result.for_provider("quark_share").ready is True
    # 账号型判定只查一次 list_storages（净开销持平）。
    assert client.list_storages_calls == 1


async def test_gateway_derives_account_providers_independently_from_working_storages() -> None:
    # 挂了夸克账号（work）、UC 账号处于非 work 状态 → 夸克可用、UC 未配置。
    client = LegacyDeriveClient(
        legacy_capabilities(),
        storages=(_storage("Quark"), _storage("UC", status="disabled")),
    )
    gateway = OpenListCapabilityGateway(client)

    result = await gateway.get_capabilities()

    assert result.mode == "discovered"
    assert result.for_provider("quark_share").ready is True
    quark = result.for_provider("quark_share")
    assert quark.configured is True and quark.temporary_storage is True
    uc = result.for_provider("uc_share")
    assert uc.ready is False
    assert uc.configured is False and uc.temporary_storage is True
    assert "夸克" not in uc.message
    assert "UC" in uc.message


async def test_gateway_derives_123_readiness_from_registered_stock_driver() -> None:
    client = LegacyDeriveClient(legacy_capabilities(), drivers=("123PanShare", "Local"))
    gateway = OpenListCapabilityGateway(client)

    result = await gateway.get_capabilities()

    assert result.mode == "discovered"
    item = result.for_provider("123_share")
    assert item.ready is True
    # 分享驱动型「无需额外账号」的诚实说明。
    assert "无需额外账号" in item.message


async def test_gateway_reports_123_unsupported_when_stock_driver_is_absent() -> None:
    client = LegacyDeriveClient(legacy_capabilities(), drivers=("Local",))
    gateway = OpenListCapabilityGateway(client)

    result = await gateway.get_capabilities()

    capability = result.for_provider("123_share")
    assert capability.ready is False
    assert capability.temporary_storage is False
    assert "123PanShare" in capability.message


async def test_gateway_derives_pikpak_readiness_from_registered_stock_driver() -> None:
    client = LegacyDeriveClient(legacy_capabilities(), drivers=("PikPakShare", "Local"))
    gateway = OpenListCapabilityGateway(client)

    result = await gateway.get_capabilities()

    assert result.mode == "discovered"
    assert result.for_provider("pikpak_share").ready is True


@pytest.mark.parametrize(
    ("share_driver", "account_driver", "expected"),
    [
        (False, False, (False, False)),
        (True, False, (False, True)),
        (True, True, (True, True)),
    ],
)
async def test_baidu_account_backed_capability_matrix(
    share_driver: bool,
    account_driver: bool,
    expected: tuple[bool, bool],
) -> None:
    client = LegacyDeriveClient(
        legacy_capabilities(),
        storages=(_storage("BaiduNetdisk"),) if account_driver else (),
        drivers=("BaiduShare2",) if share_driver else (),
    )
    gateway = OpenListCapabilityGateway(client)

    item = (await gateway.get_capabilities()).for_provider("baidu_share")

    assert item is not None
    assert (item.configured, item.temporary_storage) == expected


@pytest.mark.parametrize(
    ("provider", "share_driver", "account_driver"),
    [
        ("baidu_share", "BaiduShare2", "BaiduNetdisk"),
        ("189_share", "189Share", "189CloudPC"),
        ("thunder_share", "ThunderShare", "ThunderBrowser"),
        ("guangya_share", "GuangYaPanShare", "GuangYaPan"),
    ],
)
async def test_powerlist_account_backed_provider_requires_working_account(
    provider: str,
    share_driver: str,
    account_driver: str,
) -> None:
    client = LegacyDeriveClient(
        legacy_capabilities(),
        storages=(_storage(account_driver, status="disabled"),),
        drivers=(share_driver,),
    )

    item = (await OpenListCapabilityGateway(client).get_capabilities()).for_provider(provider)

    assert item is not None
    assert item.ready is False
    assert item.configured is False
    assert item.temporary_storage is True
    assert account_driver in (item.message or "")


@pytest.mark.parametrize(
    ("provider", "share_driver", "account_driver"),
    [
        ("baidu_share", "BaiduShare2", "BaiduNetdisk"),
        ("189_share", "189Share", "189CloudPC"),
        ("thunder_share", "ThunderShare", "ThunderBrowser"),
        ("guangya_share", "GuangYaPanShare", "GuangYaPan"),
    ],
)
async def test_powerlist_account_backed_provider_is_ready_when_both_drivers_are_ready(
    provider: str,
    share_driver: str,
    account_driver: str,
) -> None:
    client = LegacyDeriveClient(
        legacy_capabilities(),
        storages=(_storage(account_driver),),
        drivers=(share_driver,),
    )

    item = (await OpenListCapabilityGateway(client).get_capabilities()).for_provider(provider)

    assert item is not None
    assert item.ready is True
    assert item.temporary_storage is True


async def test_thunder_cas_requires_working_189cloudpc() -> None:
    client = LegacyDeriveClient(
        legacy_capabilities(),
        storages=(_storage("ThunderBrowser"),),
        drivers=("ThunderShare",),
    )
    gateway = OpenListCapabilityGateway(client)

    with pytest.raises(NetdiskRapidError) as exc:
        await gateway.require_source_ready("thunder_share", "/share/Movie.CAS")

    assert exc.value.code == "OPENLIST_PROVIDER_NOT_CONFIGURED"
    assert "189CloudPC" in exc.value.message
    assert client.list_storages_calls == 2


async def test_thunder_cas_accepts_working_189cloudpc() -> None:
    client = LegacyDeriveClient(
        legacy_capabilities(),
        storages=(_storage("ThunderBrowser"), _storage("189CloudPC")),
        drivers=("ThunderShare",),
    )
    gateway = OpenListCapabilityGateway(client)

    await gateway.require_source_ready("thunder_share", "/share/Movie.cas")

    assert client.list_storages_calls == 2


async def test_normal_thunder_file_does_not_require_189cloudpc() -> None:
    client = LegacyDeriveClient(
        legacy_capabilities(),
        storages=(_storage("ThunderBrowser"),),
        drivers=("ThunderShare",),
    )
    gateway = OpenListCapabilityGateway(client)

    await gateway.require_source_ready("thunder_share", "/share/Movie.mkv")

    assert client.list_storages_calls == 1


async def test_gateway_keeps_legacy_when_stock_client_lacks_listers() -> None:
    # 无 list_storages / list_driver_names 的客户端无法推导，保持 legacy（首次任务时验证）。
    gateway = OpenListCapabilityGateway(FakeCapabilityClient(legacy_capabilities()))

    result = await gateway.get_capabilities()

    assert result.mode == "legacy_create_probe"


async def test_gateway_marks_aliyun_ready_when_account_storage_and_share_driver_present() -> None:
    # 阿里账号型判定：源用 AliyundriveShare 分享驱动、凭证用 AliyundriveOpen 账号存储，两者齐备才可用。
    client = LegacyDeriveClient(
        legacy_capabilities(),
        storages=(_storage("AliyundriveOpen"),),
        drivers=("AliyundriveShare", "Local"),
    )
    gateway = OpenListCapabilityGateway(client)

    result = await gateway.get_capabilities()

    item = result.for_provider("aliyun_share")
    assert item.ready is True
    assert item.temporary_storage is True


async def test_gateway_marks_aliyun_unconfigured_without_account_storage() -> None:
    # 分享驱动在、但没挂阿里账号存储 → 未配置（去 OpenList 挂阿里账号）。
    client = LegacyDeriveClient(
        legacy_capabilities(),
        storages=(),
        drivers=("AliyundriveShare",),
    )
    gateway = OpenListCapabilityGateway(client)

    result = await gateway.get_capabilities()

    item = result.for_provider("aliyun_share")
    assert item.ready is False
    assert item.configured is False
    assert item.temporary_storage is True
    assert "阿里" in item.message


async def test_gateway_marks_aliyun_unsupported_when_share_driver_absent() -> None:
    # 挂了阿里账号、但此版 OpenList 无 AliyundriveShare 分享驱动 → 不支持（temporary_storage=False）。
    client = LegacyDeriveClient(
        legacy_capabilities(),
        storages=(_storage("AliyundriveOpen"),),
        drivers=("Local",),
    )
    gateway = OpenListCapabilityGateway(client)

    result = await gateway.get_capabilities()

    item = result.for_provider("aliyun_share")
    assert item.ready is False
    assert item.temporary_storage is False
    assert "AliyundriveShare" in item.message
