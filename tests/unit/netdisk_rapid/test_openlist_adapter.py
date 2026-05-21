from datetime import UTC, datetime, timedelta

import pytest

from services.netdisk_rapid.models import DetectedShare, OpenListInput, TemporaryResourceRecord
from services.netdisk_rapid.openlist_adapter import OpenListAdapter
from services.netdisk_rapid.openlist_fallback import OpenListDynamicTemplateRegistry, OpenListFallbackResolver
from services.netdisk_rapid.range_reader import HttpRangeReader, PreflightDownload
from services.netdisk_rapid.temp_resources import InMemoryTemporaryResourceRegistry

pytestmark = pytest.mark.asyncio


class FakeResponse:
    def __init__(self, status_code: int, content: bytes, headers=None):
        self.status_code = status_code
        self.content = content
        self.headers = headers or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"status {self.status_code}")


class FakeHttpClient:
    def __init__(self, status_code=206, headers=None):
        self.status_code = status_code
        self.headers = headers
        self.requests = []

    def get(self, url, headers=None):
        request_headers = headers or {}
        self.requests.append((url, request_headers))
        if self.headers is not None:
            return FakeResponse(self.status_code, b"abc", self.headers)
        if request_headers.get("Range") == "bytes=0-0":
            return FakeResponse(self.status_code, b"a", {"Content-Range": "bytes 0-0/20", "Content-Length": "1"})
        return FakeResponse(self.status_code, b"abc", {"Content-Range": "bytes 10-12/20", "Content-Length": "3"})


class FakeOpenListApi:
    def get_path_item(self, path):
        return item(path=path)

    def list_path(self, path):
        return [item(path=f"{path}/a.mkv"), item(path=f"{path}/b.mkv")]

    def get_share_item(self, share_id, password):
        assert share_id == "sid"
        assert password == "pw"
        return item(path="/share/a.mkv")

    def create_temporary_storage(self, detected):
        expires = datetime.now(UTC) + timedelta(minutes=15)
        return TemporaryResourceRecord("tmp-1", "openlist_storage", detected.provider, "/tmp/qid", None, detected.share_id, expires, "pending")

    def get_dynamic_share_item(self, temporary):
        return item(path=f"{temporary.mount_path}/a.mkv")


def item(path):
    return {
        "name": path.rsplit("/", 1)[-1],
        "size": 6,
        "is_dir": False,
        "hashinfo": "sha1:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa md5:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
        "path": path,
        "raw_url": "https://example.invalid/a.mkv",
        "headers": {"User-Agent": "test"},
    }


async def test_http_range_reader_and_preflight_validate_range_headers():
    client = FakeHttpClient()
    reader = HttpRangeReader("https://example.invalid/file", {"User-Agent": "test"}, client=client)

    assert await reader.read_range(10, 3) == b"abc"
    result = await PreflightDownload().check(reader)

    assert client.requests[0][1]["Range"] == "bytes=10-12"
    assert result.ok is True
    assert result.range_supported is True


async def test_preflight_rejects_206_without_required_headers():
    client = FakeHttpClient(status_code=206, headers={"Content-Length": "1"})
    reader = HttpRangeReader("https://example.invalid/file", {}, client=client)

    result = await PreflightDownload().check(reader)

    assert result.ok is False
    assert result.error_code == "SOURCE_CONTENT_RANGE_INVALID"


async def test_openlist_path_and_share_items_parse_hash_bundle():
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())

    path_obj = await adapter.object_for_input(OpenListInput("path", "/movies/a.mkv", None, None, None))
    share_obj = await adapter.object_for_input(OpenListInput("share", None, "sid", "pw", None))

    assert path_obj.hashes.sha1 == "A" * 40
    assert path_obj.hashes.md5 == "b" * 32
    assert share_obj.identity.startswith("openlist:share:")
    assert ":sid:" in share_obj.identity


async def test_openlist_lists_directory_for_batch():
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())

    children = await adapter.list_directory("/movies")

    assert [child.name for child in children] == ["a.mkv", "b.mkv"]


async def test_dynamic_share_registers_temporary_storage_before_returning_source():
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    registry = InMemoryTemporaryResourceRegistry()
    resolver = OpenListFallbackResolver(
        adapter=adapter,
        temp_registry=registry,
        template_registry=OpenListDynamicTemplateRegistry(frozenset({"quark_share"})),
    )
    detected = DetectedShare("quark_share", "qid", None, "https://pan.quark.cn/s/qid", "high")

    result = await resolver.resolve_dynamic_share(detected)

    assert result.source.path == "/tmp/qid/a.mkv"
    assert registry.get("tmp-1").cleanup_status == "pending"


async def test_dynamic_share_rejects_unverified_provider_template():
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    registry = InMemoryTemporaryResourceRegistry()
    resolver = OpenListFallbackResolver(
        adapter=adapter,
        temp_registry=registry,
        template_registry=OpenListDynamicTemplateRegistry(frozenset({"quark_share"})),
    )
    detected = DetectedShare("baidu_share", "sid", None, "https://pan.baidu.com/s/sid", "high")

    try:
        await resolver.resolve_dynamic_share(detected)
    except Exception as exc:
        assert getattr(exc, "code", None) == "OPENLIST_FALLBACK_UNAVAILABLE"
    else:
        raise AssertionError("expected OPENLIST_FALLBACK_UNAVAILABLE")
