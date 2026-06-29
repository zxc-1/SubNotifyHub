import pytest

from services.netdisk_rapid.material_resolver import RapidMaterialResolver
from services.netdisk_rapid.models import HashBundle, MaterialMode, SourceObject, SourceStage
from services.netdisk_rapid.target_capabilities import TargetCapabilityRegistry


@pytest.mark.asyncio
async def test_115_rejects_md5_only_without_full_hybrid_read():
    resolver = RapidMaterialResolver(
        allow_hybrid_hash=True,
        hybrid_max_bytes=20 * 1024 * 1024 * 1024,
        target_capabilities=TargetCapabilityRegistry.default(),
        target_type="115_normal",
    )
    source = SourceObject(
        provider="189",
        identity="189:file:1",
        path="/movie.mkv",
        name="movie.mkv",
        size=1024,
        is_dir=False,
        hashes=HashBundle(md5="b" * 32),
    )

    material = await resolver.resolve_from_source(source, reader=None, source_stage=SourceStage.OPENLIST)

    assert material.mode is MaterialMode.REJECT
    assert material.reason == "SOURCE_HASH_UNUSABLE_FOR_TARGET"


@pytest.mark.asyncio
async def test_115_uses_sha1_and_reads_only_preid():
    class Reader:
        def __init__(self):
            self.calls = []

        async def read_range(self, offset, length):
            self.calls.append((offset, length))
            return b"a" * length

    reader = Reader()
    resolver = RapidMaterialResolver(
        allow_hybrid_hash=True,
        hybrid_max_bytes=20 * 1024 * 1024 * 1024,
        target_capabilities=TargetCapabilityRegistry.default(),
        target_type="115_normal",
    )
    source = SourceObject(
        provider="123",
        identity="123:file:1",
        path="/movie.mkv",
        name="movie.mkv",
        size=10 * 1024 * 1024,
        is_dir=False,
        hashes=HashBundle(sha1="A" * 40, md5="b" * 32),
    )

    material = await resolver.resolve_from_source(source, reader=reader, source_stage=SourceStage.OPENLIST)

    assert material.full_sha1 == "A" * 40
    assert reader.calls == [(0, 128 * 1024)]
