from __future__ import annotations

import hashlib
from typing import Awaitable, Callable

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import MaterialMode, RangeReader, RapidMaterial, SourceObject, SourceStage


class RapidMaterialResolver:
    def __init__(
        self,
        *,
        allow_hybrid_hash: bool,
        preid_size: int = 128 * 1024,
        hybrid_max_bytes: int = 2 * 1024 * 1024 * 1024,
        chunk_size: int = 8 * 1024 * 1024,
        target_capabilities=None,
        target_type: str | None = None,
    ) -> None:
        self.allow_hybrid_hash = _option_bool(allow_hybrid_hash)
        self.preid_size = 0 if preid_size < 0 else preid_size
        self.hybrid_max_bytes = hybrid_max_bytes
        self.chunk_size = 1 if chunk_size == 0 else chunk_size
        self.target_capabilities = target_capabilities
        self.target_type = target_type

    async def resolve_from_source(
        self,
        obj: SourceObject,
        reader: RangeReader | None,
        source_stage: SourceStage,
        *,
        progress_sink: Callable[[int, int], Awaitable[None] | None] | None = None,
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
        if self.target_capabilities is not None and self.target_type:
            if obj.hashes.md5 or obj.hashes.gcid or obj.hashes.provider_hash.get("gcid"):
                if not self.target_capabilities.can_use(obj.hashes, self.target_type):
                    return self._reject(obj, "SOURCE_HASH_UNUSABLE_FOR_TARGET")
        if not self.allow_hybrid_hash:
            return self._reject(obj, "SOURCE_HASH_UNAVAILABLE")
        if reader is None:
            return self._reject(obj, "SOURCE_RANGE_UNAVAILABLE")
        if obj.size > self.hybrid_max_bytes:
            return self._reject(obj, "SOURCE_HYBRID_SIZE_LIMIT")
        full_sha1, preid = await self._hash_stream(reader, obj.size, progress_sink=progress_sink)
        return RapidMaterial(
            MaterialMode.HYBRID_HASH_THEN_RAPID,
            SourceStage.HYBRID,
            obj.name,
            obj.size,
            full_sha1,
            preid,
            True,
            "streamed_hash",
        )

    async def _hash_stream(
        self,
        reader: RangeReader,
        size: int,
        *,
        progress_sink: Callable[[int, int], Awaitable[None] | None] | None = None,
    ) -> tuple[str, str]:
        full = hashlib.sha1()
        preid = hashlib.sha1()
        offset = 0
        remaining_preid = min(size, self.preid_size)
        while offset < size:
            length = min(self.chunk_size, size - offset)
            chunk: bytes = await reader.read_range(offset, length)
            if not chunk:
                raise NetdiskRapidError("SOURCE_RANGE_UNAVAILABLE", f"empty chunk at offset {offset}")
            full.update(chunk)
            if remaining_preid > 0:
                preid_chunk = chunk[:remaining_preid]
                preid.update(preid_chunk)
                remaining_preid -= len(preid_chunk)
            offset += len(chunk)
            if progress_sink is not None:
                await maybe_await(progress_sink(min(offset, size), size))
        return full.hexdigest().upper(), preid.hexdigest()

    def _normalize_sha1(self, value: str | None) -> str | None:
        normalized = (value or "").strip().upper()
        if len(normalized) != 40:
            return None
        if any(ch not in "0123456789ABCDEF" for ch in normalized):
            return None
        return normalized

    def _reject(self, obj: SourceObject, reason: str) -> RapidMaterial:
        return RapidMaterial(MaterialMode.REJECT, SourceStage.NONE, obj.name, obj.size, None, None, False, reason)


def _option_bool(value: object) -> bool:
    if isinstance(value, str) and value.strip().lower() == "false":
        return False
    return bool(value)
