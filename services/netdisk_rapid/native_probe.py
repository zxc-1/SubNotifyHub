from __future__ import annotations

from typing import Protocol

from services.netdisk_rapid.models import DetectedShare, NativeProbeResult


class NativeProbe(Protocol):
    async def probe(self, detected: DetectedShare) -> NativeProbeResult:
        """Probe provider-native transfer capabilities."""


class NativeProbeRegistry:
    def __init__(self, probes: dict[str, NativeProbe]) -> None:
        self._probes = dict(probes)

    async def probe(self, detected: DetectedShare) -> NativeProbeResult:
        probe = self._probes.get(detected.provider)
        if probe is None:
            # 无原生探测能力不是失败：调用方会继续走 OpenList 降级链。
            # 若在此返回 error_code，任务会落一条 REJECT attempt 并在前端渲染成假失败。
            return NativeProbeResult()
        return await probe.probe(detected)
