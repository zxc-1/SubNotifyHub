import pytest

from services.netdisk_rapid.material_resolver import RapidMaterialResolver
from services.netdisk_rapid.models import HashBundle, MaterialMode, SourceCapability, SourceObject, SourceStage

pytestmark = pytest.mark.asyncio


class FakeReader:
    def __init__(self, chunks):
        self.chunks = chunks
        self.calls = []

    async def read_range(self, offset: int, length: int) -> bytes:
        self.calls.append((offset, length))
        return self.chunks[(offset, length)]


def source(hashes: HashBundle, size=6):
    return SourceObject(
        provider="openlist",
        identity="id-1",
        path="/a.bin",
        name="a.bin",
        size=size,
        is_dir=False,
        hashes=hashes,
        capability=SourceCapability(can_read_range=True),
        link_url="https://example.invalid/a.bin",
    )


async def test_resolver_uses_sha1_for_strict_material():
    resolver = RapidMaterialResolver(allow_hybrid_hash=False)

    material = await resolver.resolve_from_source(
        source(HashBundle(sha1="b" * 40, provenance="openlist")),
        FakeReader({(0, 6): b"abcdef"}),
        SourceStage.OPENLIST,
    )

    assert material.mode is MaterialMode.STRICT_RAPID
    assert material.full_sha1 == "B" * 40
    assert material.preid == "1f8ac10f23c5b5bc1167bda84b833e5c057a77d2"


async def test_resolver_rejects_md5_only_when_hybrid_disabled():
    resolver = RapidMaterialResolver(allow_hybrid_hash=False)

    material = await resolver.resolve_from_source(source(HashBundle(md5="b" * 32, provenance="openlist")), None, SourceStage.OPENLIST)

    assert material.mode is MaterialMode.REJECT
    assert material.reason == "SOURCE_HASH_UNAVAILABLE"


async def test_resolver_hybrid_hashes_streaming_chunks_when_allowed():
    reader = FakeReader({(0, 3): b"abc", (3, 3): b"def"})
    resolver = RapidMaterialResolver(allow_hybrid_hash=True, hybrid_max_bytes=10, chunk_size=3)

    material = await resolver.resolve_from_source(source(HashBundle(provenance="openlist")), reader, SourceStage.OPENLIST)

    assert material.mode is MaterialMode.HYBRID_HASH_THEN_RAPID
    assert material.source_stage is SourceStage.HYBRID
    assert material.full_sha1 == "1f8ac10f23c5b5bc1167bda84b833e5c057a77d2".upper()


async def test_resolver_reports_hybrid_hash_progress_after_each_chunk():
    reader = FakeReader({(0, 3): b"abc", (3, 3): b"def"})
    resolver = RapidMaterialResolver(allow_hybrid_hash=True, hybrid_max_bytes=10, chunk_size=3)
    updates: list[tuple[int, int]] = []

    async def progress_sink(done: int, total: int) -> None:
        updates.append((done, total))

    material = await resolver.resolve_from_source(
        source(HashBundle(provenance="openlist")),
        reader,
        SourceStage.OPENLIST,
        progress_sink=progress_sink,
    )

    assert material.mode is MaterialMode.HYBRID_HASH_THEN_RAPID
    assert updates == [(3, 6), (6, 6)]


async def test_resolver_rejects_negative_size_before_hashing():
    reader = FakeReader({})
    resolver = RapidMaterialResolver(allow_hybrid_hash=True, hybrid_max_bytes=10, chunk_size=3)

    material = await resolver.resolve_from_source(source(HashBundle(provenance="openlist"), size=-1), reader, SourceStage.OPENLIST)

    assert material.mode is MaterialMode.REJECT
    assert material.reason == "SOURCE_METADATA_INVALID"
    assert reader.calls == []


async def test_resolver_rejects_boolean_size_before_hashing():
    reader = FakeReader({})
    resolver = RapidMaterialResolver(allow_hybrid_hash=True, hybrid_max_bytes=10, chunk_size=3)

    material = await resolver.resolve_from_source(source(HashBundle(provenance="openlist"), size=False), reader, SourceStage.OPENLIST)

    assert material.mode is MaterialMode.REJECT
    assert material.reason == "SOURCE_METADATA_INVALID"
    assert reader.calls == []


async def test_resolver_rejects_noninteger_size_before_hashing():
    reader = FakeReader({})
    resolver = RapidMaterialResolver(allow_hybrid_hash=True, hybrid_max_bytes=10, chunk_size=3)

    material = await resolver.resolve_from_source(source(HashBundle(provenance="openlist"), size="6"), reader, SourceStage.OPENLIST)

    assert material.mode is MaterialMode.REJECT
    assert material.reason == "SOURCE_METADATA_INVALID"
    assert reader.calls == []


async def test_resolver_treats_string_false_allow_hybrid_hash_as_disabled():
    reader = FakeReader({})
    resolver = RapidMaterialResolver(allow_hybrid_hash="false")

    material = await resolver.resolve_from_source(source(HashBundle(provenance="openlist")), reader, SourceStage.OPENLIST)

    assert material.mode is MaterialMode.REJECT
    assert material.reason == "SOURCE_HASH_UNAVAILABLE"
    assert reader.calls == []


async def test_resolver_clamps_zero_chunk_size_to_one_byte():
    reader = FakeReader({(0, 1): b"a", (1, 1): b"b"})
    resolver = RapidMaterialResolver(allow_hybrid_hash=True, hybrid_max_bytes=10, chunk_size=0)

    material = await resolver.resolve_from_source(source(HashBundle(provenance="openlist"), size=2), reader, SourceStage.OPENLIST)

    assert material.mode is MaterialMode.HYBRID_HASH_THEN_RAPID
    assert reader.calls == [(0, 1), (1, 1)]


async def test_resolver_clamps_negative_preid_size_before_strict_preid_read():
    reader = FakeReader({(0, 0): b""})
    resolver = RapidMaterialResolver(allow_hybrid_hash=False, preid_size=-1)

    material = await resolver.resolve_from_source(
        source(HashBundle(sha1="b" * 40, provenance="openlist")),
        reader,
        SourceStage.OPENLIST,
    )

    assert material.mode is MaterialMode.STRICT_RAPID
    assert reader.calls == [(0, 0)]


async def test_resolver_default_stream_chunk_is_large_enough_for_remote_sources() -> None:
    resolver = RapidMaterialResolver(allow_hybrid_hash=True)

    assert resolver.chunk_size == 8 * 1024 * 1024
