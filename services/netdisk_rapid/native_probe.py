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
            return NativeProbeResult(
                error_code="NATIVE_PROBE_UNIMPLEMENTED",
                error_message=f"native probe is not implemented for {detected.provider}",
            )
        return await probe.probe(detected)
