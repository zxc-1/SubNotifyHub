from __future__ import annotations

import pytest

from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.range_reader import HttpRangeReader, PreflightDownload

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _stub_public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    """默认把主机名解析到公网 IP，让范围行为测试不依赖真实 DNS。

    SSRF 专项测试可在函数体内再次 monkeypatch 覆盖为私网/元数据地址。
    """
    import socket as _socket

    def _fake_getaddrinfo(host, *_args, **_kwargs):
        return [(_socket.AF_INET, _socket.SOCK_STREAM, 6, "", ("93.184.216.34", 80))]

    monkeypatch.setattr("services.netdisk_rapid.range_reader.socket.getaddrinfo", _fake_getaddrinfo)


class FakeResponse:
    def __init__(self, status_code: int, content: bytes, headers: dict[str, str] | None = None) -> None:
        self.status_code = status_code
        self.content = content
        self.headers = headers or {}

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"status {self.status_code}")


class FakeClient:
    def __init__(self, response: FakeResponse) -> None:
        self.response = response
        self.requests = []

    def get(self, url: str, headers: dict[str, str] | None = None) -> FakeResponse:
        self.requests.append((url, headers or {}))
        return self.response


async def test_http_range_reader_requires_206_content_range_and_exact_length() -> None:
    client = FakeClient(FakeResponse(206, b"abc", {"Content-Range": "bytes 10-12/20", "Content-Length": "3"}))
    reader = HttpRangeReader("https://example.invalid/file", {"User-Agent": "test"}, client=client)

    assert await reader.read_range(10, 3) == b"abc"
    assert client.requests[0][1]["Range"] == "bytes=10-12"


@pytest.mark.parametrize(
    ("status", "headers", "content", "code"),
    [
        (200, {"Content-Length": "3"}, b"abc", "SOURCE_RANGE_UNAVAILABLE"),
        (206, {"Content-Length": "3"}, b"abc", "SOURCE_CONTENT_RANGE_INVALID"),
        (206, {"Content-Range": "bytes 0-2/20", "Content-Length": "3"}, b"abc", "SOURCE_CONTENT_RANGE_INVALID"),
        (206, {"Content-Range": "bytes 10-12/20", "Content-Length": "2"}, b"ab", "SOURCE_RANGE_LENGTH_MISMATCH"),
        (401, {}, b"", "SOURCE_LINK_AUTH_FAILED"),
        (403, {}, b"", "SOURCE_LINK_AUTH_FAILED"),
        (404, {}, b"", "SOURCE_LINK_NOT_FOUND"),
        (416, {}, b"", "SOURCE_RANGE_INVALID"),
        (500, {}, b"", "SOURCE_RANGE_UPSTREAM_FAILED"),
    ],
)
async def test_http_range_reader_maps_strict_errors(status: int, headers: dict[str, str], content: bytes, code: str) -> None:
    reader = HttpRangeReader("https://example.invalid/file", {}, client=FakeClient(FakeResponse(status, content, headers)))

    with pytest.raises(NetdiskRapidError) as exc_info:
        await reader.read_range(10, 3)

    assert exc_info.value.code == code


async def test_preflight_uses_strict_reader_result() -> None:
    reader = HttpRangeReader(
        "https://example.invalid/file",
        {},
        client=FakeClient(FakeResponse(206, b"a", {"Content-Range": "bytes 0-0/20", "Content-Length": "1"})),
    )

    result = await PreflightDownload().check(reader)

    assert result.ok is True
    assert result.range_supported is True


class RaisingClient:
    def __init__(self) -> None:
        self.requests = []

    def get(self, url: str, headers: dict[str, str] | None = None):
        self.requests.append((url, headers or {}))
        raise AssertionError("unsafe URL must be rejected before HTTP request")


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "http://127.0.0.1/file",
        "http://[::1]/file",
        "http://169.254.169.254/latest/meta-data",
        "http://localhost/file",
    ],
)
async def test_http_range_reader_blocks_unsafe_source_urls_before_request(url: str) -> None:
    client = RaisingClient()
    reader = HttpRangeReader(url, {}, client=client)

    with pytest.raises(NetdiskRapidError) as exc_info:
        await reader.read_range(0, 1)

    assert exc_info.value.code == "SOURCE_URL_BLOCKED"
    assert client.requests == []


async def test_http_range_reader_blocks_unsafe_redirect_location() -> None:
    response = FakeResponse(302, b"", {"Location": "http://127.0.0.1/private"})
    reader = HttpRangeReader("https://download.example/file", {}, client=FakeClient(response))

    with pytest.raises(NetdiskRapidError) as exc_info:
        await reader.read_range(0, 1)

    assert exc_info.value.code == "SOURCE_URL_BLOCKED"


async def test_http_range_reader_blocks_hostname_resolving_to_private_ip(monkeypatch: pytest.MonkeyPatch) -> None:
    import socket as _socket

    def _fake_getaddrinfo(host, *_args, **_kwargs):
        assert host == "evil.example"
        return [(_socket.AF_INET, _socket.SOCK_STREAM, 6, "", ("169.254.169.254", 80))]

    monkeypatch.setattr("services.netdisk_rapid.range_reader.socket.getaddrinfo", _fake_getaddrinfo)
    client = RaisingClient()
    reader = HttpRangeReader("http://evil.example/latest/meta-data", {}, client=client)

    with pytest.raises(NetdiskRapidError) as exc_info:
        await reader.read_range(0, 1)

    assert exc_info.value.code == "SOURCE_URL_BLOCKED"
    assert client.requests == []


async def test_http_range_reader_allows_hostname_resolving_to_public_ip(monkeypatch: pytest.MonkeyPatch) -> None:
    import socket as _socket

    def _fake_getaddrinfo(host, *_args, **_kwargs):
        return [(_socket.AF_INET, _socket.SOCK_STREAM, 6, "", ("93.184.216.34", 80))]

    monkeypatch.setattr("services.netdisk_rapid.range_reader.socket.getaddrinfo", _fake_getaddrinfo)
    client = FakeClient(FakeResponse(206, b"a", {"Content-Range": "bytes 0-0/20", "Content-Length": "1"}))
    reader = HttpRangeReader("https://good.example/file", {}, client=client)

    assert await reader.read_range(0, 1) == b"a"
    assert client.requests[0][0] == "https://good.example/file"


async def test_http_range_reader_rejects_content_range_end_beyond_total_size() -> None:
    reader = HttpRangeReader(
        "https://example.invalid/file",
        {},
        client=FakeClient(FakeResponse(206, b"abc", {"Content-Range": "bytes 0-2/2", "Content-Length": "3"})),
    )

    with pytest.raises(NetdiskRapidError) as exc_info:
        await reader.read_range(0, 3)

    assert exc_info.value.code == "SOURCE_CONTENT_RANGE_INVALID"


async def test_http_range_reader_rejects_nonnumeric_content_length_with_domain_error() -> None:
    reader = HttpRangeReader(
        "https://example.invalid/file",
        {},
        client=FakeClient(FakeResponse(206, b"abc", {"Content-Range": "bytes 0-2/20", "Content-Length": "abc"})),
    )

    with pytest.raises(NetdiskRapidError) as exc_info:
        await reader.read_range(0, 3)

    assert exc_info.value.code == "SOURCE_RANGE_LENGTH_MISMATCH"


async def test_http_range_reader_rejects_boolean_offset_or_length_before_request() -> None:
    client = RaisingClient()
    reader = HttpRangeReader("https://example.invalid/file", {}, client=client)

    with pytest.raises(NetdiskRapidError) as exc_info:
        await reader.read_range(True, 1)

    assert exc_info.value.code == "SOURCE_RANGE_INVALID"
    assert client.requests == []

    with pytest.raises(NetdiskRapidError) as exc_info:
        await reader.read_range(0, True)

    assert exc_info.value.code == "SOURCE_RANGE_INVALID"
    assert client.requests == []


async def test_http_range_reader_rejects_noninteger_offset_or_length_before_request() -> None:
    client = RaisingClient()
    reader = HttpRangeReader("https://example.invalid/file", {}, client=client)

    with pytest.raises(NetdiskRapidError) as exc_info:
        await reader.read_range("0", 1)

    assert exc_info.value.code == "SOURCE_RANGE_INVALID"
    assert client.requests == []

    with pytest.raises(NetdiskRapidError) as exc_info:
        await reader.read_range(0, "1")

    assert exc_info.value.code == "SOURCE_RANGE_INVALID"
    assert client.requests == []


async def test_http_range_reader_rejects_noninteger_status_code_with_domain_error() -> None:
    reader = HttpRangeReader(
        "https://example.invalid/file",
        {},
        client=FakeClient(FakeResponse("206", b"abc", {"Content-Range": "bytes 0-2/20", "Content-Length": "3"})),
    )

    with pytest.raises(NetdiskRapidError) as exc_info:
        await reader.read_range(0, 3)

    assert exc_info.value.code == "SOURCE_RANGE_UNAVAILABLE"


async def test_http_range_reader_rejects_nonnumeric_status_code_with_domain_error() -> None:
    reader = HttpRangeReader(
        "https://example.invalid/file",
        {},
        client=FakeClient(FakeResponse("abc", b"abc", {"Content-Range": "bytes 0-2/20", "Content-Length": "3"})),
    )

    with pytest.raises(NetdiskRapidError) as exc_info:
        await reader.read_range(0, 3)

    assert exc_info.value.code == "SOURCE_RANGE_UNAVAILABLE"


async def test_http_range_reader_allows_explicit_trusted_openlist_host() -> None:
    client = FakeClient(FakeResponse(206, b"a", {"Content-Range": "bytes 0-0/20", "Content-Length": "1"}))
    reader = HttpRangeReader("http://localhost:5244/d/file", {}, client=client, allowed_hosts={"localhost"})

    assert await reader.read_range(0, 1) == b"a"
