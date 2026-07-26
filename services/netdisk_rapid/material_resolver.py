from __future__ import annotations

import hashlib

from services.netdisk_rapid.models import MaterialMode, RangeReader, RapidMaterial, SourceObject, SourceStage


class RapidMaterialResolver:
    def __init__(
        self,
        *,
        preid_size: int = 128 * 1024,
    ) -> None:
        self.preid_size = 0 if preid_size < 0 else preid_size

    async def resolve_from_source(
        self,
        obj: SourceObject,
        reader: RangeReader | None,
        source_stage: SourceStage,
    ) -> RapidMaterial:
        if obj.is_dir:
            return self._reject(obj, "SOURCE_IS_DIRECTORY")
        if not isinstance(obj.size, int) or isinstance(obj.size, bool) or obj.size < 0:
            return self._reject(obj, "SOURCE_METADATA_INVALID")
        sha1 = self._normalize_sha1(obj.hashes.sha1)
        if sha1 is not None:
            if reader is None:
                return self._reject(obj, "SOURCE_RANGE_UNAVAILABLE")
            preid = hashlib.sha1(await reader.read_range(0, min(obj.size, self.preid_size))).hexdigest()
            return RapidMaterial(MaterialMode.STRICT_RAPID, source_stage, obj.name, obj.size, sha1, preid, True, f"{source_stage.value}.sha1")
        return self._reject(obj, "SOURCE_HASH_UNAVAILABLE")

    def _normalize_sha1(self, value: str | None) -> str | None:
        normalized = (value or "").strip().upper()
        if len(normalized) != 40:
            return None
        if any(ch not in "0123456789ABCDEF" for ch in normalized):
            return None
        return normalized

    def _reject(self, obj: SourceObject, reason: str) -> RapidMaterial:
        return RapidMaterial(MaterialMode.REJECT, SourceStage.NONE, obj.name, obj.size, None, None, False, reason)
