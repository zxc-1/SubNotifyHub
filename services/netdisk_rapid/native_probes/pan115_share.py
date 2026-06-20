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
        if not isinstance(info, dict):
            return self._invalid_response()
        if isinstance(info.get("size"), bool):
            return self._invalid_response()
        try:
            size = int(info["size"])
        except (KeyError, TypeError, ValueError):
            return self._invalid_response()
        if size < 0:
            return self._invalid_response()
        file_id = str(info.get("file_id") or "").strip()
        name = str(info.get("name") or "").strip()
        if not file_id or not name:
            return self._invalid_response()
        candidate = SameProviderReceiveCandidate(
            provider="115_share",
            share_code=str(info.get("share_code") or detected.share_id),
            receive_code=str(info.get("receive_code") or detected.password or "") or None,
            snap_id=str(info.get("snap_id") or "") or None,
            cid=str(info.get("cid") or "") or None,
            file_id=file_id,
            name=name,
            size=size,
        )
        sha1 = str(info.get("sha1") or "").strip().upper()
        if len(sha1) != 40 or any(ch not in "0123456789ABCDEF" for ch in sha1):
            return NativeProbeResult(
                receive_candidate=candidate,
                metadata_hashes=HashBundle(provenance="native_share"),
                error_code="NATIVE_PROBE_INSUFFICIENT",
                error_message="115 share file did not expose a valid SHA1",
            )

        url = str(info.get("download_url") or "").strip()
        if not url:
            return NativeProbeResult(
                receive_candidate=candidate,
                metadata_hashes=HashBundle(sha1=sha1, provenance="native_share"),
                error_code="NATIVE_PROBE_INSUFFICIENT",
                error_message="115 share file did not expose a download_url",
            )
        headers_obj = info.get("headers") or {}
        if not isinstance(headers_obj, dict):
            return self._invalid_response("115 share inspect payload headers are invalid")
        headers = {key: value for key, value in headers_obj.items() if isinstance(key, str) and isinstance(value, str)}
        try:
            reader = self._reader_factory(url, headers)
            preid = hashlib.sha1(await reader.read_range(0, min(size, 128 * 1024))).hexdigest()
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            return NativeProbeResult(
                receive_candidate=candidate,
                metadata_hashes=HashBundle(sha1=sha1, provenance="native_share"),
                error_code="NATIVE_PROBE_INSUFFICIENT",
                error_message=f"115 share range read failed: {exc}",
            )
        source = SourceObject(
            provider="115_share",
            identity=f"native:115_share:{detected.share_id}:{file_id}:{size}",
            path=file_id,
            name=name,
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

    def _invalid_response(self, message: str = "115 share inspect payload is invalid") -> NativeProbeResult:
        return NativeProbeResult(
            error_code="NATIVE_PROBE_INVALID_RESPONSE",
            error_message=message,
        )
