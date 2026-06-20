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


class MalformedPan115ShareClient:
    def inspect_first_file(self, share_id: str, password: str | None):
        assert share_id == "swn123"
        assert password == "abcd"
        return {
            "share_code": "swn123",
            "receive_code": "abcd",
            "file_id": "fid-1",
            "name": "a.mkv",
            "size": "unknown",
        }


class MalformedHeadersPan115ShareClient:
    def inspect_first_file(self, share_id: str, password: str | None):
        assert share_id == "swn123"
        assert password == "abcd"
        return {
            "share_code": "swn123",
            "receive_code": "abcd",
            "file_id": "fid-1",
            "name": "a.mkv",
            "size": 6,
            "sha1": "A" * 40,
            "download_url": "https://example.invalid/a.mkv",
            "headers": ["bad"],
        }


class MissingDownloadUrlPan115ShareClient:
    def inspect_first_file(self, share_id: str, password: str | None):
        assert share_id == "swn123"
        assert password == "abcd"
        return {
            "share_code": "swn123",
            "receive_code": "abcd",
            "file_id": "fid-1",
            "name": "a.mkv",
            "size": 6,
            "sha1": "A" * 40,
            "headers": {"User-Agent": "test"},
        }


class NonHexSha1Pan115ShareClient:
    def inspect_first_file(self, share_id: str, password: str | None):
        assert share_id == "swn123"
        assert password == "abcd"
        return {
            "share_code": "swn123",
            "receive_code": "abcd",
            "file_id": "fid-1",
            "name": "a.mkv",
            "size": 6,
            "sha1": "Z" * 40,
            "download_url": "https://example.invalid/a.mkv",
            "headers": {"User-Agent": "test"},
        }


class NegativeSizePan115ShareClient:
    def inspect_first_file(self, share_id: str, password: str | None):
        assert share_id == "swn123"
        assert password == "abcd"
        return {
            "share_code": "swn123",
            "receive_code": "abcd",
            "file_id": "fid-1",
            "name": "a.mkv",
            "size": -1,
            "sha1": "A" * 40,
            "download_url": "https://example.invalid/a.mkv",
            "headers": {"User-Agent": "test"},
        }


class BooleanSizePan115ShareClient:
    def inspect_first_file(self, share_id: str, password: str | None):
        assert share_id == "swn123"
        assert password == "abcd"
        return {
            "share_code": "swn123",
            "receive_code": "abcd",
            "file_id": "fid-1",
            "name": "a.mkv",
            "size": True,
            "sha1": "A" * 40,
            "download_url": "https://example.invalid/a.mkv",
            "headers": {"User-Agent": "test"},
        }


class DirtyHeadersPan115ShareClient:
    def inspect_first_file(self, share_id: str, password: str | None):
        assert share_id == "swn123"
        assert password == "abcd"
        return {
            "share_code": "swn123",
            "receive_code": "abcd",
            "file_id": "fid-1",
            "name": "a.mkv",
            "size": 6,
            "sha1": "A" * 40,
            "download_url": "https://example.invalid/a.mkv",
            "headers": {True: "secret", "User-Agent": "test", "X-Bad": ["bad"]},
        }


class FakeReader:
    async def read_range(self, offset: int, length: int) -> bytes:
        return b"abcdef"[offset : offset + length]


class FailingReader:
    async def read_range(self, offset: int, length: int) -> bytes:
        raise RuntimeError(f"range failed at {offset}:{length}")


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


async def test_115_share_probe_rejects_malformed_inspect_payload_with_native_probe_error():
    detected = DetectedShare("115_share", "swn123", "abcd", "https://115.com/s/swn123", "high")
    reader_calls: list[tuple[str, dict[str, str]]] = []

    def reader_factory(url: str, headers: dict[str, str]) -> FakeReader:
        reader_calls.append((url, headers))
        return FakeReader()

    probe = Pan115ShareNativeProbe(client=MalformedPan115ShareClient(), reader_factory=reader_factory)

    result = await probe.probe(detected)

    assert result.material is None
    assert result.source_object is None
    assert result.receive_candidate is None
    assert result.error_code == "NATIVE_PROBE_INVALID_RESPONSE"
    assert "inspect" in (result.error_message or "")
    assert reader_calls == []


async def test_115_share_probe_rejects_malformed_headers_with_native_probe_error():
    detected = DetectedShare("115_share", "swn123", "abcd", "https://115.com/s/swn123", "high")
    reader_calls: list[tuple[str, dict[str, str]]] = []

    def reader_factory(url: str, headers: dict[str, str]) -> FakeReader:
        reader_calls.append((url, headers))
        return FakeReader()

    probe = Pan115ShareNativeProbe(client=MalformedHeadersPan115ShareClient(), reader_factory=reader_factory)

    result = await probe.probe(detected)

    assert result.material is None
    assert result.source_object is None
    assert result.error_code == "NATIVE_PROBE_INVALID_RESPONSE"
    assert "headers" in (result.error_message or "")
    assert reader_calls == []


async def test_115_share_probe_reports_insufficient_when_download_url_missing_without_reader():
    detected = DetectedShare("115_share", "swn123", "abcd", "https://115.com/s/swn123", "high")
    reader_calls: list[tuple[str, dict[str, str]]] = []

    def reader_factory(url: str, headers: dict[str, str]) -> FakeReader:
        reader_calls.append((url, headers))
        return FakeReader()

    probe = Pan115ShareNativeProbe(client=MissingDownloadUrlPan115ShareClient(), reader_factory=reader_factory)

    result = await probe.probe(detected)

    assert result.material is None
    assert result.source_object is None
    assert result.range_reader is None
    assert result.receive_candidate is not None
    assert result.error_code == "NATIVE_PROBE_INSUFFICIENT"
    assert "download_url" in (result.error_message or "")
    assert reader_calls == []


async def test_115_share_probe_reports_insufficient_when_preid_range_read_fails():
    detected = DetectedShare("115_share", "swn123", "abcd", "https://115.com/s/swn123", "high")
    probe = Pan115ShareNativeProbe(client=FakePan115ShareClient(), reader_factory=lambda url, headers: FailingReader())

    result = await probe.probe(detected)

    assert result.material is None
    assert result.source_object is None
    assert result.range_reader is None
    assert result.receive_candidate is not None
    assert result.error_code == "NATIVE_PROBE_INSUFFICIENT"
    assert "range" in (result.error_message or "")


async def test_115_share_probe_reports_insufficient_for_non_hex_sha1_without_reader():
    detected = DetectedShare("115_share", "swn123", "abcd", "https://115.com/s/swn123", "high")
    reader_calls: list[tuple[str, dict[str, str]]] = []

    def reader_factory(url: str, headers: dict[str, str]) -> FakeReader:
        reader_calls.append((url, headers))
        return FakeReader()

    probe = Pan115ShareNativeProbe(client=NonHexSha1Pan115ShareClient(), reader_factory=reader_factory)

    result = await probe.probe(detected)

    assert result.material is None
    assert result.source_object is None
    assert result.range_reader is None
    assert result.receive_candidate is not None
    assert result.error_code == "NATIVE_PROBE_INSUFFICIENT"
    assert "SHA1" in (result.error_message or "")
    assert reader_calls == []


async def test_115_share_probe_rejects_negative_size_with_native_probe_error():
    detected = DetectedShare("115_share", "swn123", "abcd", "https://115.com/s/swn123", "high")
    reader_calls: list[tuple[str, dict[str, str]]] = []

    def reader_factory(url: str, headers: dict[str, str]) -> FakeReader:
        reader_calls.append((url, headers))
        return FakeReader()

    probe = Pan115ShareNativeProbe(client=NegativeSizePan115ShareClient(), reader_factory=reader_factory)

    result = await probe.probe(detected)

    assert result.material is None
    assert result.source_object is None
    assert result.receive_candidate is None
    assert result.error_code == "NATIVE_PROBE_INVALID_RESPONSE"
    assert "inspect" in (result.error_message or "")
    assert reader_calls == []


async def test_115_share_probe_rejects_boolean_size_with_native_probe_error():
    detected = DetectedShare("115_share", "swn123", "abcd", "https://115.com/s/swn123", "high")
    reader_calls: list[tuple[str, dict[str, str]]] = []

    def reader_factory(url: str, headers: dict[str, str]) -> FakeReader:
        reader_calls.append((url, headers))
        return FakeReader()

    probe = Pan115ShareNativeProbe(client=BooleanSizePan115ShareClient(), reader_factory=reader_factory)

    result = await probe.probe(detected)

    assert result.material is None
    assert result.source_object is None
    assert result.receive_candidate is None
    assert result.error_code == "NATIVE_PROBE_INVALID_RESPONSE"
    assert "inspect" in (result.error_message or "")
    assert reader_calls == []


async def test_115_share_probe_filters_nonstring_headers_before_reader():
    detected = DetectedShare("115_share", "swn123", "abcd", "https://115.com/s/swn123", "high")
    reader_calls: list[tuple[str, dict[str, str]]] = []

    def reader_factory(url: str, headers: dict[str, str]) -> FakeReader:
        reader_calls.append((url, headers))
        return FakeReader()

    probe = Pan115ShareNativeProbe(client=DirtyHeadersPan115ShareClient(), reader_factory=reader_factory)

    result = await probe.probe(detected)

    assert result.error_code is None
    assert reader_calls == [("https://example.invalid/a.mkv", {"User-Agent": "test"})]
    assert result.source_object is not None
    assert result.source_object.link_headers == {"User-Agent": "test"}
