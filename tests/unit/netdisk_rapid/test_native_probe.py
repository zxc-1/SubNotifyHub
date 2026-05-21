import pytest

from services.netdisk_rapid.models import DetectedShare, MaterialMode, SourceStage
from services.netdisk_rapid.native_probe import NativeProbeRegistry
from services.netdisk_rapid.native_probes.pan115_share import Pan115ShareNativeProbe

pytestmark = pytest.mark.asyncio


class FakePan115ShareClient:
    def inspect_first_file(self, share_id: str, password: str | None):
        assert share_id == "swn123"
        assert password == "abcd"
        return {
            "share_code": "swn123",
            "receive_code": "abcd",
            "snap_id": "snap-1",
            "cid": "0",
            "file_id": "fid-1",
            "name": "a.mkv",
            "size": 6,
            "sha1": "A" * 40,
            "download_url": "https://example.invalid/a.mkv",
            "headers": {"User-Agent": "test"},
        }


class FakeReader:
    async def read_range(self, offset: int, length: int) -> bytes:
        return b"abcdef"[offset : offset + length]


async def test_registry_returns_unimplemented_for_unknown_probe():
    detected = DetectedShare("quark_share", "qid", None, "https://pan.quark.cn/s/qid", "high")
    result = await NativeProbeRegistry({}).probe(detected)

    assert result.material is None
    assert result.error_code == "NATIVE_PROBE_UNIMPLEMENTED"


async def test_115_share_probe_returns_receive_candidate_strict_material_and_identity():
    detected = DetectedShare("115_share", "swn123", "abcd", "https://115.com/s/swn123", "high")
    probe = Pan115ShareNativeProbe(client=FakePan115ShareClient(), reader_factory=lambda url, headers: FakeReader())

    result = await probe.probe(detected)

    assert result.receive_candidate is not None
    assert result.receive_candidate.share_code == "swn123"
    assert result.material is not None
    assert result.material.mode is MaterialMode.STRICT_RAPID
    assert result.material.source_stage is SourceStage.NATIVE
    assert result.material.full_sha1 == "A" * 40
    assert result.material.preid == "1f8ac10f23c5b5bc1167bda84b833e5c057a77d2"
    assert result.source_object.identity == "native:115_share:swn123:fid-1:6"
    assert result.range_reader is not None
