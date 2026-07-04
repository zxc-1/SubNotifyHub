import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.proof import ProofBuilder, ProofRangeResolver
from services.netdisk_rapid.task_store import InMemoryNetdiskRapidStore

pytestmark = pytest.mark.asyncio


class FakeReader:
    def __init__(self):
        self.calls = []

    async def read_range(self, offset: int, length: int) -> bytes:
        self.calls.append((offset, length))
        return b"abcdef"[offset : offset + length]


class ShortReader:
    def __init__(self):
        self.calls = []

    async def read_range(self, offset: int, length: int) -> bytes:
        self.calls.append((offset, length))
        return b"a"


async def test_resolver_parses_bytes_range():
    assert ProofRangeResolver().parse("bytes=2-4") == (2, 3)
    assert ProofRangeResolver().parse("2-4") == (2, 3)


async def test_resolver_rejects_nonstring_sign_check_with_domain_error():
    with pytest.raises(NetdiskRapidError) as exc_info:
        ProofRangeResolver().parse(None)

    assert exc_info.value.code == "PROOF_RANGE_PARSE_FAILED"
    assert "unsupported sign_check" in exc_info.value.message


async def test_proof_builder_uses_store_cache_for_same_sign_check():
    reader = FakeReader()
    store = InMemoryNetdiskRapidStore()
    builder = ProofBuilder(store=store, resolver=ProofRangeResolver())

    first = await builder.sign_val("A" * 40, 6, "bytes=1-3", reader)
    second = await builder.sign_val("A" * 40, 6, "bytes=1-3", reader)

    assert first == second
    assert reader.calls == [(1, 3)]


async def test_proof_builder_rejects_sign_check_range_beyond_source_size_before_reading():
    reader = FakeReader()
    builder = ProofBuilder(store=InMemoryNetdiskRapidStore(), resolver=ProofRangeResolver())

    with pytest.raises(NetdiskRapidError) as exc_info:
        await builder.sign_val("A" * 40, 6, "bytes=6-7", reader)

    assert exc_info.value.code == "PROOF_RANGE_PARSE_FAILED"
    assert "source size" in exc_info.value.message
    assert reader.calls == []


async def test_proof_builder_rejects_boolean_source_size_before_reading():
    reader = FakeReader()
    builder = ProofBuilder(store=InMemoryNetdiskRapidStore(), resolver=ProofRangeResolver())

    with pytest.raises(NetdiskRapidError) as exc_info:
        await builder.sign_val("A" * 40, True, "bytes=0-0", reader)

    assert exc_info.value.code == "PROOF_RANGE_PARSE_FAILED"
    assert "source size" in exc_info.value.message
    assert reader.calls == []


async def test_proof_builder_rejects_noninteger_source_size_before_reading():
    reader = FakeReader()
    builder = ProofBuilder(store=InMemoryNetdiskRapidStore(), resolver=ProofRangeResolver())

    with pytest.raises(NetdiskRapidError) as exc_info:
        await builder.sign_val("A" * 40, "6", "bytes=0-0", reader)

    assert exc_info.value.code == "PROOF_RANGE_PARSE_FAILED"
    assert "source size" in exc_info.value.message
    assert reader.calls == []


async def test_proof_builder_rejects_short_reader_response_before_caching():
    reader = ShortReader()
    store = InMemoryNetdiskRapidStore()
    builder = ProofBuilder(store=store, resolver=ProofRangeResolver())

    with pytest.raises(NetdiskRapidError) as exc_info:
        await builder.sign_val("A" * 40, 6, "bytes=0-2", reader)

    assert exc_info.value.code == "SOURCE_RANGE_LENGTH_MISMATCH"
    assert reader.calls == [(0, 3)]
    assert store.get_proof("A" * 40, 6, "bytes=0-2") is None


async def test_proof_builder_reads_large_range_in_chunks_with_same_digest():
    import hashlib

    reader = FakeReader()
    store = InMemoryNetdiskRapidStore()
    # chunk_size=2 强制把 6 字节 range 拆成 3 次子 range 读，增量算 sha1，避免整块入内存。
    builder = ProofBuilder(store=store, resolver=ProofRangeResolver(), chunk_size=2)

    value = await builder.sign_val("A" * 40, 6, "bytes=0-5", reader)

    assert reader.calls == [(0, 2), (2, 2), (4, 2)]
    assert value == hashlib.sha1(b"abcdef").hexdigest()


async def test_proof_builder_small_range_stays_single_read():
    reader = FakeReader()
    store = InMemoryNetdiskRapidStore()
    # range 不超过 chunk_size 时保持单次读，零请求放大（不破坏既有小 range 行为）。
    builder = ProofBuilder(store=store, resolver=ProofRangeResolver(), chunk_size=1024)

    await builder.sign_val("A" * 40, 6, "bytes=1-3", reader)

    assert reader.calls == [(1, 3)]
