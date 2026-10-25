from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.openlist_capabilities import OpenListCapabilities, OpenListCapabilityGateway, OpenListProviderCapability

pytestmark = pytest.mark.asyncio


class NoProbe:
    def __getattr__(self, name):
        pytest.fail(f"retired gateway accessed capability client or credential: {name}")

    def __call__(self):
        pytest.fail("retired gateway evaluated probe clock")


@pytest.mark.parametrize("refresh", [False, True])
async def test_gateway_get_capabilities_retires_without_probe_cache_or_credentials(refresh):
    gateway = OpenListCapabilityGateway(NoProbe(), ttl_seconds=60, clock=NoProbe(), credential_gateway=NoProbe())

    with pytest.raises(NetdiskRapidError) as error:
        await gateway.get_capabilities(refresh=refresh)

    assert error.value.code == "OPENLIST_RETIRED"


@pytest.mark.parametrize(
    "provider",
    ["quark_share", "uc_share", "baidu_share", "123_share", "pikpak_share", "aliyun_share", "189_share", "thunder_share", "guangya_share", "unknown", ""],
)
@pytest.mark.parametrize("method", ["require_temporary_storage", "require_source_ready"])
async def test_gateway_provider_requirements_retire_without_readiness_fallback(provider, method):
    gateway = OpenListCapabilityGateway(NoProbe(), credential_gateway=NoProbe())

    with pytest.raises(NetdiskRapidError) as error:
        await getattr(gateway, method)(provider)

    assert error.value.code == "OPENLIST_RETIRED"


@pytest.mark.parametrize("mode", ["discovered", "legacy_create_probe"])
async def test_historical_capability_models_remain_readable(mode):
    providers = (
        OpenListProviderCapability("quark_share", True, True, "historical"),
        OpenListProviderCapability("uc_share", False, True),
        OpenListProviderCapability("123_share", True, False),
    )
    recorded = datetime(2026, 1, 1, tzinfo=UTC)
    capabilities = OpenListCapabilities(mode, providers, recorded)

    assert capabilities.for_provider("quark_share").ready is True
    assert capabilities.for_provider("uc_share").ready is False
    assert capabilities.for_provider("123_share").ready is False
    assert capabilities.for_provider("unknown") is None
    assert asdict(capabilities)["checked_at"] == recorded
    assert capabilities.mode == mode
