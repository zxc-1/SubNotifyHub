import pytest

from services.netdisk_rapid.proof import ProofBuilder, ProofRangeResolver
from services.netdisk_rapid.task_store import InMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


class FakeReader:
    def __init__(self):
        self.calls = []

    async def read_range(self, offset: int, length: int) -> bytes:
        self.calls.append((offset, length))
        return b"abcdef"[offset : offset + length]


async def test_resolver_parses_bytes_range():
    assert ProofRangeResolver().parse("bytes=2-4") == (2, 3)
    assert ProofRangeResolver().parse("2-4") == (2, 3)


async def test_proof_builder_uses_store_cache_for_same_sign_check():
    reader = FakeReader()
    store = InMemoryNetdiskRapidStore()
    builder = ProofBuilder(store=store, resolver=ProofRangeResolver())

    first = await builder.sign_val("A" * 40, 6, "bytes=1-3", reader)
    second = await builder.sign_val("A" * 40, 6, "bytes=1-3", reader)

    assert first == second
    assert reader.calls == [(1, 3)]
