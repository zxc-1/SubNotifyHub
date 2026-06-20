from __future__ import annotations

import hashlib
import re

from services.netdisk_rapid.async_utils import maybe_await
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import ProofCacheKey, RangeReader
from services.netdisk_rapid.task_store import InMemoryNetdiskRapidStore


class ProofRangeResolver:
    _PATTERN = re.compile(r"(?:bytes=)?(\d+)-(\d+)")

    def parse(self, sign_check: str) -> tuple[int, int]:
        if not isinstance(sign_check, str):
            raise NetdiskRapidError("PROOF_RANGE_PARSE_FAILED", f"unsupported sign_check: {sign_check}")
        match = self._PATTERN.fullmatch(sign_check.strip())
        if match is None:
            raise NetdiskRapidError("PROOF_RANGE_PARSE_FAILED", f"unsupported sign_check: {sign_check}")
        start = int(match.group(1))
        end = int(match.group(2))
        if end < start:
            raise NetdiskRapidError("PROOF_RANGE_PARSE_FAILED", f"invalid sign_check: {sign_check}")
        return start, end - start + 1


class ProofBuilder:
    def __init__(self, *, store: InMemoryNetdiskRapidStore, resolver: ProofRangeResolver) -> None:
        self.store = store
        self.resolver = resolver

    async def sign_val(self, full_sha1: str, size: int, sign_check: str, reader: RangeReader) -> str:
        key = ProofCacheKey(full_sha1.upper(), size, sign_check)
        cached = await self._get_cached(key)
        if cached is not None:
            return cached
        offset, length = self.resolver.parse(sign_check)
        if not isinstance(size, int) or isinstance(size, bool) or offset + length > size:
            raise NetdiskRapidError("PROOF_RANGE_PARSE_FAILED", "sign_check range exceeds source size")
        chunk = await reader.read_range(offset, length)
        if len(chunk) != length:
            raise NetdiskRapidError("SOURCE_RANGE_LENGTH_MISMATCH", "proof range length mismatch")
        value = hashlib.sha1(chunk).hexdigest()
        await self._save_cached(key, value)
        return value

    async def _get_cached(self, key: ProofCacheKey) -> str | None:
        getter = getattr(self.store, "get_proof_record", None)
        if callable(getter):
            return await maybe_await(getter(key))
        return await maybe_await(self.store.get_proof(key.full_sha1, key.size, key.sign_check))

    async def _save_cached(self, key: ProofCacheKey, value: str) -> None:
        saver = getattr(self.store, "save_proof_record", None)
        if callable(saver):
            await maybe_await(saver(key, value))
            return
        await maybe_await(self.store.save_proof(key.full_sha1, key.size, key.sign_check, value))
