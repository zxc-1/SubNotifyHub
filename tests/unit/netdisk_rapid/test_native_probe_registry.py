from __future__ import annotations

import pytest

from services.netdisk_rapid.models import DetectedShare
from services.netdisk_rapid.native_probe import NativeProbeRegistry

pytestmark = pytest.mark.asyncio


def _detected(provider: str = "quark_share") -> DetectedShare:
    return DetectedShare(provider, "sid", None, f"https://example.invalid/{provider}", "high")


async def test_registry_without_probe_reports_no_error():
    """无 native probe 的 provider 不是失败：115 移除后 registry 恒空，
    若这里带 error_code，每个分享任务都会落一条假失败 attempt。"""
    registry = NativeProbeRegistry({})

    result = await registry.probe(_detected())

    assert result.error_code is None
    assert result.error_message is None
    assert result.has_strict_material is False


async def test_registry_delegates_to_registered_probe():
    class StubProbe:
        def __init__(self) -> None:
            self.seen: list[str] = []

        async def probe(self, detected: DetectedShare):
            self.seen.append(detected.provider)
            return "probe-result"

    probe = StubProbe()
    registry = NativeProbeRegistry({"quark_share": probe})

    result = await registry.probe(_detected("quark_share"))

    assert result == "probe-result"
    assert probe.seen == ["quark_share"]
