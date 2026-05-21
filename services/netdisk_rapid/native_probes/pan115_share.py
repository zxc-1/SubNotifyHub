from __future__ import annotations

import hashlib
from collections.abc import Callable
from typing import Any

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.models import (
    DetectedShare,
    HashBundle,
    MaterialMode,
    NativeProbeResult,
    RangeReader,
    RapidMaterial,
    SameProviderReceiveCandidate,
    SourceCapability,
    SourceObject,
    SourceStage,
)


class Pan115ShareNativeProbe:
    def __init__(self, *, client: Any, reader_factory: Callable[[str, dict[str, str]], RangeReader]) -> None:
        self._client = client
        self._reader_factory = reader_factory

    async def probe(self, detected: DetectedShare) -> NativeProbeResult:
        info = await maybe_await(self._client.inspect_first_file(detected.share_id, detected.password))
        size = int(info["size"])
        file_id = str(info["file_id"])
        candidate = SameProviderReceiveCandidate(
            provider="115_share",
            share_code=str(info.get("share_code") or detected.share_id),
            receive_code=str(info.get("receive_code") or detected.password or "") or None,
            snap_id=str(info.get("snap_id") or "") or None,
            cid=str(info.get("cid") or "") or None,
            file_id=file_id,
            name=str(info["name"]),
            size=size,
        )
        sha1 = str(info.get("sha1") or "").strip().upper()
        if len(sha1) != 40:
            return NativeProbeResult(
                receive_candidate=candidate,
                metadata_hashes=HashBundle(provenance="native_share"),
                error_code="NATIVE_PROBE_INSUFFICIENT",
                error_message="115 share file did not expose a valid SHA1",
            )

        url = str(info.get("download_url") or "")
        headers = {str(key): str(value) for key, value in dict(info.get("headers") or {}).items()}
        reader = self._reader_factory(url, headers)
        preid = hashlib.sha1(await reader.read_range(0, min(size, 128 * 1024))).hexdigest()
        source = SourceObject(
            provider="115_share",
            identity=f"native:115_share:{detected.share_id}:{file_id}:{size}",
            path=file_id,
            name=str(info["name"]),
            size=size,
            is_dir=False,
            hashes=HashBundle(sha1=sha1, provenance="native_share"),
            capability=SourceCapability(can_direct_receive=True, can_read_range=True, can_get_download_link=bool(url)),
            link_url=url or None,
            link_headers=headers,
        )
        material = RapidMaterial(
            mode=MaterialMode.STRICT_RAPID,
            source_stage=SourceStage.NATIVE,
            name=source.name,
            size=source.size,
            full_sha1=sha1,
            preid=preid,
            range_reader_available=True,
            reason="native.115_share.sha1",
        )
        return NativeProbeResult(material=material, source_object=source, range_reader=reader, receive_candidate=candidate)
