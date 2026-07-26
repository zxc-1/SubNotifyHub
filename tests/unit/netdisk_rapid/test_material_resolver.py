import pytest

from services.netdisk_rapid.material_resolver import RapidMaterialResolver
from services.netdisk_rapid.models import HashBundle, MaterialMode, SourceCapability, SourceObject, SourceStage

pytestmark = pytest.mark.asyncio


class FakeReader:
    def __init__(self, payload: bytes = b"abcdef") -> None:
        self.payload = payload
        self.calls: list[tuple[int, int]] = []

    async def read_range(self, offset: int, length: int) -> bytes:
        self.calls.append((offset, length))
        return self.payload[offset : offset + length]


def source(hashes: HashBundle, *, size: object = 6, is_dir: bool = False) -> SourceObject:
    return SourceObject(
        provider="openlist",
        identity="id-1",
        path="/a.bin",
        name="a.bin",
        size=size,  # type: ignore[arg-type]
        is_dir=is_dir,
        hashes=hashes,
        capability=SourceCapability(can_read_range=True),
        link_url="https://example.invalid/a.bin",
    )


async def test_resolver_uses_openlist_sha1_and_reads_only_preid() -> None:
    reader = FakeReader(b"a" * (256 * 1024))

    material = await RapidMaterialResolver().resolve_from_source(
        source(HashBundle(sha1="b" * 40, provenance="openlist"), size=10 * 1024 * 1024),
        reader,
        SourceStage.OPENLIST,
    )

    assert material.mode is MaterialMode.STRICT_RAPID
    assert material.full_sha1 == "B" * 40
    assert reader.calls == [(0, 128 * 1024)]


async def test_resolver_without_sha1_rejects_without_reading_body() -> None:
    reader = FakeReader()

    material = await RapidMaterialResolver().resolve_from_source(
        source(HashBundle(md5="b" * 32, provenance="openlist")),
        reader,
        SourceStage.OPENLIST,
    )

    assert material.mode is MaterialMode.REJECT
    assert material.reason == "SOURCE_HASH_UNAVAILABLE"
    assert reader.calls == []


@pytest.mark.parametrize("size", [-1, False, "6"])
async def test_resolver_rejects_invalid_size_before_reading(size: object) -> None:
    reader = FakeReader()

    material = await RapidMaterialResolver().resolve_from_source(
        source(HashBundle(sha1="b" * 40), size=size),
        reader,
        SourceStage.OPENLIST,
    )

    assert material.mode is MaterialMode.REJECT
    assert material.reason == "SOURCE_METADATA_INVALID"
    assert reader.calls == []


async def test_resolver_rejects_directory_before_reading() -> None:
    reader = FakeReader()

    material = await RapidMaterialResolver().resolve_from_source(
        source(HashBundle(sha1="b" * 40), is_dir=True),
        reader,
        SourceStage.OPENLIST,
    )

    assert material.reason == "SOURCE_IS_DIRECTORY"
    assert reader.calls == []


async def test_resolver_requires_range_reader_for_preid() -> None:
    material = await RapidMaterialResolver().resolve_from_source(
        source(HashBundle(sha1="b" * 40)),
        None,
        SourceStage.OPENLIST,
    )

    assert material.reason == "SOURCE_RANGE_UNAVAILABLE"


async def test_resolver_clamps_negative_preid_size() -> None:
    reader = FakeReader()

    material = await RapidMaterialResolver(preid_size=-1).resolve_from_source(
        source(HashBundle(sha1="b" * 40)),
        reader,
        SourceStage.OPENLIST,
    )

    assert material.mode is MaterialMode.STRICT_RAPID
    assert reader.calls == [(0, 0)]
