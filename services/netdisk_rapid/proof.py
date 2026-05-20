from __future__ import annotations

import hashlib
import re

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import RangeReader
from services.netdisk_rapid.task_store import InMemoryNetdiskRapidStore


class ProofRangeResolver:
    _PATTERN = re.compile(r"(?:bytes=)?(\d+)-(\d+)")

    def parse(self, sign_check: str) -> tuple[int, int]:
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
        cached = self.store.get_proof(full_sha1, size, sign_check)
        if cached is not None:
            return cached
        offset, length = self.resolver.parse(sign_check)
        value = hashlib.sha1(await reader.read_range(offset, length)).hexdigest()
        self.store.save_proof(full_sha1, size, sign_check, value)
        return value
