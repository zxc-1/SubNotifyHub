import pytest

from services.netdisk_rapid.material_resolver import RapidMaterialResolver
from services.netdisk_rapid.models import HashBundle, MaterialMode, SourceCapability, SourceObject, SourceStage

pytestmark = pytest.mark.asyncio


class FakeReader:
    def __init__(self, chunks):
        self.chunks = chunks

    async def read_range(self, offset: int, length: int) -> bytes:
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
