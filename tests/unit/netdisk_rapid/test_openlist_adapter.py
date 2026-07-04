from datetime import UTC, datetime, timedelta

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.models import DetectedShare, OpenListInput, TemporaryResourceRecord
from services.netdisk_rapid.openlist_adapter import OpenListAdapter
from services.netdisk_rapid.openlist_client import OpenListPage
from services.netdisk_rapid.openlist_fallback import OpenListDynamicTemplateRegistry, OpenListFallbackResolver
from services.netdisk_rapid.range_reader import HttpRangeReader, PreflightDownload
from services.netdisk_rapid.temp_resources import InMemoryTemporaryResourceRegistry

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _stub_dns_to_public_ip(monkeypatch: pytest.MonkeyPatch) -> None:
    """默认把主机名解析成公网 IP，让范围读取行为测试不依赖真实 DNS。

    SSRF 拦截逻辑（域名解析到私网/元数据地址应被拒）由 test_range_reader.py 专项覆盖。
    """
    import socket as _socket

    def _fake_getaddrinfo(host, *_args, **_kwargs):
        return [(_socket.AF_INET, _socket.SOCK_STREAM, 6, "", ("93.184.216.34", 80))]

    monkeypatch.setattr("services.netdisk_rapid.range_reader.socket.getaddrinfo", _fake_getaddrinfo)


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


async def test_openlist_path_input_strips_path_before_api_request() -> None:
    class RecordingPathApi(FakeOpenListApi):
        def __init__(self) -> None:
            self.paths: list[str] = []

        def get_path_item(self, path):
            self.paths.append(path)
            return super().get_path_item(path)

    api = RecordingPathApi()
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=api)

    source = await adapter.object_for_input(OpenListInput("path", " /movies/a.mkv ", None, None, None))

    assert api.paths == ["/movies/a.mkv"]
    assert source.path == "/movies/a.mkv"


async def test_openlist_path_input_rejects_blank_path_before_api_request() -> None:
    class RecordingPathApi(FakeOpenListApi):
        def __init__(self) -> None:
            self.paths: list[str] = []

        def get_path_item(self, path):
            self.paths.append(path)
            return super().get_path_item(path)

    api = RecordingPathApi()
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=api)

    with pytest.raises(NetdiskRapidError) as exc_info:
        await adapter.object_for_input(OpenListInput("path", "   ", None, None, None))

    assert exc_info.value.code == "OPENLIST_REQUEST_INVALID"
    assert api.paths == []


async def test_openlist_path_input_rejects_nonstring_path_before_api_request() -> None:
    class RecordingPathApi(FakeOpenListApi):
        def __init__(self) -> None:
            self.paths: list[object] = []

        def get_path_item(self, path):
            self.paths.append(path)
            return super().get_path_item(path)

    api = RecordingPathApi()
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=api)

    with pytest.raises(NetdiskRapidError) as exc_info:
        await adapter.object_for_input(OpenListInput("path", True, None, None, None))

    assert exc_info.value.code == "OPENLIST_REQUEST_INVALID"
    assert api.paths == []


async def test_openlist_share_input_strips_request_values_before_api_request() -> None:
    class RecordingShareApi(FakeOpenListApi):
        def __init__(self) -> None:
            self.calls: list[tuple[str, str | None, str | None]] = []

        def get_share_item(self, share_id, password, entry_path=None):
            self.calls.append((share_id, password, entry_path))
            return item(path=entry_path or "/share/a.mkv")

    api = RecordingShareApi()
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=api)

    source = await adapter.object_for_input(OpenListInput("share", " /dir/a.mkv ", " sid ", " pw ", None))

    assert api.calls == [("sid", "pw", "/dir/a.mkv")]
    assert source.path == "/dir/a.mkv"


async def test_openlist_share_input_rejects_blank_share_id_before_api_request() -> None:
    class RecordingShareApi(FakeOpenListApi):
        def __init__(self) -> None:
            self.calls: list[tuple[str, str | None, str | None]] = []

        def get_share_item(self, share_id, password, entry_path=None):
            self.calls.append((share_id, password, entry_path))
            return item(path="/share/a.mkv")

    api = RecordingShareApi()
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=api)

    with pytest.raises(NetdiskRapidError) as exc_info:
        await adapter.object_for_input(OpenListInput("share", "/dir/a.mkv", "   ", "pw", None))

    assert exc_info.value.code == "OPENLIST_REQUEST_INVALID"
    assert api.calls == []


async def test_openlist_share_input_rejects_nonstring_share_id_before_api_request() -> None:
    class RecordingShareApi(FakeOpenListApi):
        def __init__(self) -> None:
            self.calls: list[tuple[object, str | None, str | None]] = []

        def get_share_item(self, share_id, password, entry_path=None):
            self.calls.append((share_id, password, entry_path))
            return item(path="/share/a.mkv")

    api = RecordingShareApi()
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=api)

    with pytest.raises(NetdiskRapidError) as exc_info:
        await adapter.object_for_input(OpenListInput("share", "/dir/a.mkv", True, "pw", None))

    assert exc_info.value.code == "OPENLIST_REQUEST_INVALID"
    assert api.calls == []


async def test_openlist_share_input_treats_blank_optional_values_as_missing() -> None:
    class RecordingShareApi(FakeOpenListApi):
        def __init__(self) -> None:
            self.calls: list[tuple[str, str | None, str | None]] = []

        def get_share_item(self, share_id, password, entry_path=None):
            self.calls.append((share_id, password, entry_path))
            if entry_path is None:
                return {"name": "root", "path": "/", "size": 0, "is_dir": True}
            return item(path=entry_path)

    api = RecordingShareApi()
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=api)

    with pytest.raises(NetdiskRapidError) as exc_info:
        await adapter.object_for_input(OpenListInput("share", "   ", "sid", "   ", None))

    assert exc_info.value.code == "SOURCE_SHARE_ENTRY_REQUIRED"
    assert api.calls == [("sid", None, None)]


async def test_openlist_share_input_propagates_internal_typeerror() -> None:
    class BrokenShareApi(FakeOpenListApi):
        def get_share_item(self, share_id, password, entry_path=None):
            if entry_path is not None:
                raise TypeError("boom from share api")
            return super().get_share_item(share_id, password)

    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=BrokenShareApi())

    with pytest.raises(TypeError, match="boom from share api"):
        await adapter.object_for_input(OpenListInput("share", "/dir/a.mkv", "sid", "pw", None))


async def test_openlist_source_object_rejects_non_numeric_size_with_domain_error():
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    raw_item = item("/movies/a.mkv") | {"size": "unknown"}

    with pytest.raises(NetdiskRapidError) as exc_info:
        adapter.source_object_from_item("/movies/a.mkv", raw_item)

    assert exc_info.value.code == "SOURCE_METADATA_INVALID"


async def test_openlist_source_object_rejects_non_mapping_item_with_domain_error() -> None:
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())

    with pytest.raises(NetdiskRapidError) as exc_info:
        adapter.source_object_from_item("/movies/a.mkv", True)

    assert exc_info.value.code == "OPENLIST_RESPONSE_INVALID"


async def test_openlist_source_object_rejects_boolean_size_with_domain_error() -> None:
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    raw_item = item("/movies/a.mkv") | {"size": True}

    with pytest.raises(NetdiskRapidError) as exc_info:
        adapter.source_object_from_item("/movies/a.mkv", raw_item)

    assert exc_info.value.code == "SOURCE_METADATA_INVALID"


async def test_openlist_source_object_rejects_nonstring_size_with_domain_error() -> None:
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    raw_item = item("/movies/a.mkv") | {"size": ["bad"]}

    with pytest.raises(NetdiskRapidError) as exc_info:
        adapter.source_object_from_item("/movies/a.mkv", raw_item)

    assert exc_info.value.code == "SOURCE_METADATA_INVALID"


async def test_openlist_source_object_treats_string_false_is_dir_as_file():
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    raw_item = item("/movies/a.mkv") | {"is_dir": "false"}

    source = adapter.source_object_from_item("/movies/a.mkv", raw_item)

    assert source.is_dir is False
    assert source.capability.can_list is False


async def test_openlist_source_object_ignores_boolean_hash_keys() -> None:
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    raw_item = item("/movies/a.mkv") | {"hashinfo": {True: "dirty", "sha1": "a" * 40}}

    source = adapter.source_object_from_item("/movies/a.mkv", raw_item)

    assert source.hashes.sha1 == "A" * 40
    assert "true" not in source.hashes.provider_hash


async def test_openlist_source_object_ignores_boolean_provider_hash_values() -> None:
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    raw_item = item("/movies/a.mkv") | {"hashinfo": {"etag": True, "sha1": "a" * 40}}

    source = adapter.source_object_from_item("/movies/a.mkv", raw_item)

    assert source.hashes.sha1 == "A" * 40
    assert "etag" not in source.hashes.provider_hash


async def test_openlist_source_object_ignores_nonstring_provider_hash_values() -> None:
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    raw_item = item("/movies/a.mkv") | {"hashinfo": {"etag": ["bad"], "sha1": "a" * 40}}

    source = adapter.source_object_from_item("/movies/a.mkv", raw_item)

    assert source.hashes.sha1 == "A" * 40
    assert "etag" not in source.hashes.provider_hash


async def test_openlist_source_object_ignores_structured_hashinfo_text() -> None:
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    raw_item = item("/movies/a.mkv") | {"hashinfo": ["etag:dirty"]}

    source = adapter.source_object_from_item("/movies/a.mkv", raw_item)

    assert source.hashes.provider_hash == {}


async def test_openlist_source_object_ignores_boolean_hashinfo_and_uses_hash_info() -> None:
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    raw_item = item("/movies/a.mkv") | {"hashinfo": True, "hash_info": "sha1:" + "a" * 40}

    source = adapter.source_object_from_item("/movies/a.mkv", raw_item)

    assert source.hashes.sha1 == "A" * 40


async def test_openlist_source_object_ignores_dirty_hashinfo_dict_and_uses_hash_info() -> None:
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    raw_item = item("/movies/a.mkv") | {"hashinfo": {True: "dirty", "etag": True}, "hash_info": "sha1:" + "a" * 40}

    source = adapter.source_object_from_item("/movies/a.mkv", raw_item)

    assert source.hashes.sha1 == "A" * 40


async def test_openlist_source_object_ignores_blank_hashinfo_key_and_uses_hash_info() -> None:
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    raw_item = item("/movies/a.mkv") | {"hashinfo": {"   ": "dirty"}, "hash_info": "sha1:" + "a" * 40}

    source = adapter.source_object_from_item("/movies/a.mkv", raw_item)

    assert source.hashes.sha1 == "A" * 40
    assert source.hashes.provider_hash == {}


async def test_openlist_source_object_ignores_boolean_item_path() -> None:
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    raw_item = item("/movies/a.mkv") | {"path": True}

    source = adapter.source_object_from_item("/movies/a.mkv", raw_item)

    assert source.path == "/movies/a.mkv"


async def test_openlist_source_object_ignores_nonstring_item_path() -> None:
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    raw_item = item("/movies/a.mkv") | {"path": ["bad"]}

    source = adapter.source_object_from_item("/movies/a.mkv", raw_item)

    assert source.path == "/movies/a.mkv"


async def test_openlist_source_object_ignores_blank_item_path() -> None:
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    raw_item = item("/movies/a.mkv") | {"path": "   "}

    source = adapter.source_object_from_item("/movies/a.mkv", raw_item)

    assert source.path == "/movies/a.mkv"


async def test_openlist_source_object_ignores_boolean_raw_url_and_uses_url() -> None:
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    raw_item = item("/movies/a.mkv") | {"raw_url": True, "url": "https://example.invalid/fallback.mkv"}

    source = adapter.source_object_from_item("/movies/a.mkv", raw_item)

    assert source.link_url == "https://example.invalid/fallback.mkv"


async def test_openlist_source_object_ignores_nonstring_raw_url_and_uses_url() -> None:
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    raw_item = item("/movies/a.mkv") | {"raw_url": ["bad"], "url": "https://example.invalid/fallback.mkv"}

    source = adapter.source_object_from_item("/movies/a.mkv", raw_item)

    assert source.link_url == "https://example.invalid/fallback.mkv"


async def test_openlist_source_object_ignores_boolean_header_values() -> None:
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    raw_item = item("/movies/a.mkv") | {"headers": {"Authorization": True, "User-Agent": "test"}}

    source = adapter.source_object_from_item("/movies/a.mkv", raw_item)

    assert source.link_headers == {"User-Agent": "test"}


async def test_openlist_source_object_ignores_nonstring_header_values() -> None:
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    raw_item = item("/movies/a.mkv") | {"headers": {"Authorization": ["bad"], "User-Agent": "test"}}

    source = adapter.source_object_from_item("/movies/a.mkv", raw_item)

    assert source.link_headers == {"User-Agent": "test"}


async def test_openlist_source_object_ignores_boolean_header_keys() -> None:
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    raw_item = item("/movies/a.mkv") | {"headers": {True: "secret", "User-Agent": "test"}}

    source = adapter.source_object_from_item("/movies/a.mkv", raw_item)

    assert source.link_headers == {"User-Agent": "test"}


async def test_openlist_source_object_ignores_nonstring_header_keys() -> None:
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    raw_item = item("/movies/a.mkv") | {"headers": {("bad",): "secret", "User-Agent": "test"}}

    source = adapter.source_object_from_item("/movies/a.mkv", raw_item)

    assert source.link_headers == {"User-Agent": "test"}


async def test_openlist_source_object_ignores_blank_header_keys() -> None:
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    raw_item = item("/movies/a.mkv") | {"headers": {"   ": "secret", "User-Agent": "test"}}

    source = adapter.source_object_from_item("/movies/a.mkv", raw_item)

    assert source.link_headers == {"User-Agent": "test"}


async def test_openlist_source_object_strips_header_keys() -> None:
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    raw_item = item("/movies/a.mkv") | {"headers": {" X-Token ": "secret", "User-Agent": "test"}}

    source = adapter.source_object_from_item("/movies/a.mkv", raw_item)

    assert source.link_headers == {"X-Token": "secret", "User-Agent": "test"}


async def test_openlist_source_object_falls_back_to_header_alias_when_headers_are_dirty() -> None:
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    raw_item = item("/movies/a.mkv") | {"headers": {"   ": "secret"}, "header": {"X-Token": "secret"}}

    source = adapter.source_object_from_item("/movies/a.mkv", raw_item)

    assert source.link_headers == {"X-Token": "secret"}


async def test_openlist_share_object_treats_string_false_is_dir_as_file():
    class ShareApi(FakeOpenListApi):
        def get_share_item(self, share_id, password):
            assert share_id == "sid"
            assert password == "pw"
            return item(path="/share/a.mkv") | {"is_dir": "false"}

    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=ShareApi())

    source = await adapter.object_for_input(OpenListInput("share", None, "sid", "pw", None))

    assert source.is_dir is False
    assert source.capability.can_list is False


async def test_openlist_share_identity_ignores_boolean_id_and_uses_file_id() -> None:
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    raw_item = item("/share/a.mkv") | {"id": True, "file_id": "fid-1"}

    source = adapter.source_object_from_item("/share/a.mkv", raw_item, identity_kind="share", share_id="sid")

    assert ":fid-1:" in source.identity
    assert ":True:" not in source.identity


async def test_openlist_share_identity_ignores_nonstring_id_and_uses_file_id() -> None:
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    raw_item = item("/share/a.mkv") | {"id": ["bad"], "file_id": "fid-1"}

    source = adapter.source_object_from_item("/share/a.mkv", raw_item, identity_kind="share", share_id="sid")

    assert ":fid-1:" in source.identity
    assert "['bad']" not in source.identity


async def test_openlist_source_object_ignores_boolean_name() -> None:
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    raw_item = item("/movies/a.mkv") | {"name": True}

    source = adapter.source_object_from_item("/movies/a.mkv", raw_item)

    assert source.name == "a.mkv"


async def test_openlist_source_object_ignores_nonstring_name() -> None:
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    raw_item = item("/movies/a.mkv") | {"name": ["bad"]}

    source = adapter.source_object_from_item("/movies/a.mkv", raw_item)

    assert source.name == "a.mkv"


async def test_openlist_source_object_ignores_blank_name() -> None:
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    raw_item = item("/movies/a.mkv") | {"name": "   "}

    source = adapter.source_object_from_item("/movies/a.mkv", raw_item)

    assert source.name == "a.mkv"


async def test_openlist_lists_directory_for_batch():
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())

    children = await adapter.list_directory("/movies")

    assert [child.name for child in children] == ["a.mkv", "b.mkv"]


async def test_openlist_list_directory_propagates_internal_typeerror() -> None:
    class BrokenListApi(FakeOpenListApi):
        def __init__(self) -> None:
            self.calls: list[tuple[int, int]] = []

        def list_path(self, path, *, page=1, per_page=100):
            self.calls.append((page, per_page))
            if page == 1 and per_page == 100:
                raise TypeError("boom from list api")
            return [item(path=f"{path}/fallback.mkv")]

    api = BrokenListApi()
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=api)

    with pytest.raises(TypeError, match="boom from list api"):
        await adapter.list_directory("/movies")

    assert api.calls == [(1, 100)]


async def test_openlist_list_directory_ignores_boolean_item_path() -> None:
    class BooleanPathListApi(FakeOpenListApi):
        def list_path(self, path):
            return [item(path=f"{path}/a.mkv") | {"path": True}]

    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=BooleanPathListApi())

    children = await adapter.list_directory("/movies")

    assert [child.path for child in children] == ["/movies"]


async def test_openlist_list_directory_treats_string_false_has_more_as_false() -> None:
    class StringFalseHasMoreApi(FakeOpenListApi):
        def __init__(self) -> None:
            self.pages: list[int] = []

        def list_path(self, path, *, page=1, per_page=100):
            self.pages.append(page)
            if page == 1:
                return OpenListPage((item(path=f"{path}/a.mkv"),), page, per_page, has_more="false")
            return OpenListPage((), page, per_page, has_more=False)

    api = StringFalseHasMoreApi()
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=api)

    children = await adapter.list_directory("/movies")

    assert [child.path for child in children] == ["/movies/a.mkv"]
    assert api.pages == [1]


async def test_openlist_list_directory_rejects_mapping_payload_before_iterating_keys() -> None:
    class MappingListApi(FakeOpenListApi):
        def list_path(self, path):
            return {"content": [item(path=f"{path}/a.mkv")]}

    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=MappingListApi())

    with pytest.raises(NetdiskRapidError) as exc_info:
        await adapter.list_directory("/movies")

    assert exc_info.value.code == "OPENLIST_RESPONSE_INVALID"


async def test_openlist_list_directory_rejects_string_payload_before_iterating_characters() -> None:
    class TextListApi(FakeOpenListApi):
        def list_path(self, path):
            return "content"

    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=TextListApi())

    with pytest.raises(NetdiskRapidError) as exc_info:
        await adapter.list_directory("/movies")

    assert exc_info.value.code == "OPENLIST_RESPONSE_INVALID"


async def test_openlist_list_directory_rejects_none_payload_instead_of_treating_it_empty() -> None:
    class NoneListApi(FakeOpenListApi):
        def list_path(self, path):
            return None

    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=NoneListApi())

    with pytest.raises(NetdiskRapidError) as exc_info:
        await adapter.list_directory("/movies")

    assert exc_info.value.code == "OPENLIST_RESPONSE_INVALID"


async def test_openlist_list_directory_rejects_false_payload_instead_of_treating_it_empty() -> None:
    class FalseListApi(FakeOpenListApi):
        def list_path(self, path):
            return False

    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FalseListApi())

    with pytest.raises(NetdiskRapidError) as exc_info:
        await adapter.list_directory("/movies")

    assert exc_info.value.code == "OPENLIST_RESPONSE_INVALID"


async def test_openlist_list_directory_rejects_zero_payload_instead_of_leaking_type_error() -> None:
    class ZeroListApi(FakeOpenListApi):
        def list_path(self, path):
            return 0

    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=ZeroListApi())

    with pytest.raises(NetdiskRapidError) as exc_info:
        await adapter.list_directory("/movies")

    assert exc_info.value.code == "OPENLIST_RESPONSE_INVALID"


async def test_openlist_list_directory_rejects_non_mapping_items() -> None:
    class TextItemListApi(FakeOpenListApi):
        def list_path(self, path):
            return ["bad-item"]

    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=TextItemListApi())

    with pytest.raises(NetdiskRapidError) as exc_info:
        await adapter.list_directory("/movies")

    assert exc_info.value.code == "OPENLIST_RESPONSE_INVALID"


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


async def test_dynamic_share_fallback_ignores_boolean_item_path() -> None:
    class BooleanDynamicPathApi(FakeOpenListApi):
        def get_dynamic_share_item(self, temporary):
            return item(path=f"{temporary.mount_path}/a.mkv") | {"path": True}

    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=BooleanDynamicPathApi())
    resolver = OpenListFallbackResolver(
        adapter=adapter,
        temp_registry=InMemoryTemporaryResourceRegistry(),
        template_registry=OpenListDynamicTemplateRegistry(frozenset({"quark_share"})),
    )

    result = await resolver.resolve_dynamic_share(DetectedShare("quark_share", "qid", None, "https://pan.quark.cn/s/qid", "high"))

    assert result.source.path == "/tmp/qid"


async def test_dynamic_share_fallback_ignores_nonstring_item_path() -> None:
    class StructuredDynamicPathApi(FakeOpenListApi):
        def get_dynamic_share_item(self, temporary):
            return item(path=f"{temporary.mount_path}/a.mkv") | {"path": ["bad"]}

    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=StructuredDynamicPathApi())
    resolver = OpenListFallbackResolver(
        adapter=adapter,
        temp_registry=InMemoryTemporaryResourceRegistry(),
        template_registry=OpenListDynamicTemplateRegistry(frozenset({"quark_share"})),
    )

    result = await resolver.resolve_dynamic_share(DetectedShare("quark_share", "qid", None, "https://pan.quark.cn/s/qid", "high"))

    assert result.source.path == "/tmp/qid"


async def test_dynamic_share_fallback_ignores_blank_item_path() -> None:
    class BlankDynamicPathApi(FakeOpenListApi):
        def get_dynamic_share_item(self, temporary):
            return item(path=f"{temporary.mount_path}/a.mkv") | {"path": "   "}

    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=BlankDynamicPathApi())
    resolver = OpenListFallbackResolver(
        adapter=adapter,
        temp_registry=InMemoryTemporaryResourceRegistry(),
        template_registry=OpenListDynamicTemplateRegistry(frozenset({"quark_share"})),
    )

    result = await resolver.resolve_dynamic_share(DetectedShare("quark_share", "qid", None, "https://pan.quark.cn/s/qid", "high"))

    assert result.source.path == "/tmp/qid"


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


async def test_dynamic_share_rejects_missing_template_registry_with_domain_error() -> None:
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=FakeOpenListApi())
    resolver = OpenListFallbackResolver(adapter=adapter, temp_registry=InMemoryTemporaryResourceRegistry(), template_registry=None)

    with pytest.raises(NetdiskRapidError) as exc_info:
        await resolver.resolve_dynamic_share(DetectedShare("quark_share", "qid", None, "https://pan.quark.cn/s/qid", "high"))

    assert exc_info.value.code == "OPENLIST_FALLBACK_UNAVAILABLE"


async def test_dynamic_share_rejects_missing_temp_registry_before_create() -> None:
    class CountingOpenListApi(FakeOpenListApi):
        def __init__(self) -> None:
            self.create_calls = 0

        def create_temporary_storage(self, detected):
            self.create_calls += 1
            return super().create_temporary_storage(detected)

    api = CountingOpenListApi()
    adapter = OpenListAdapter(base_url="http://openlist.local", token="secret", api_client=api)
    resolver = OpenListFallbackResolver(
        adapter=adapter,
        temp_registry=None,
        template_registry=OpenListDynamicTemplateRegistry(frozenset({"quark_share"})),
    )

    with pytest.raises(NetdiskRapidError) as exc_info:
        await resolver.resolve_dynamic_share(DetectedShare("quark_share", "qid", None, "https://pan.quark.cn/s/qid", "high"))

    assert exc_info.value.code == "OPENLIST_FALLBACK_UNAVAILABLE"
    assert api.create_calls == 0
