import socket

import pytest

from services.netdisk_rapid.source_readers.pan115 import Pan115PickcodeRangeReader


@pytest.fixture(autouse=True)
def _stub_public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    """默认把主机名解析成公网 IP，让范围读取测试不依赖真实 DNS。"""

    def _fake_getaddrinfo(host, *_args, **_kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 80))]

    monkeypatch.setattr("services.netdisk_rapid.range_reader.socket.getaddrinfo", _fake_getaddrinfo)


@pytest.mark.asyncio
async def test_pickcode_reader_gets_direct_url_then_reads_range():
    class DirectClient:
        async def get_download_url(self, pickcode):
            assert pickcode == "pick-1"
            return "https://cdn.example.test/file"

    class HttpClient:
        async def get(self, url, headers):
            assert url == "https://cdn.example.test/file"
            assert headers["Range"] == "bytes=10-14"
            return type(
                "Response",
                (),
                {
                    "status_code": 206,
                    "headers": {"Content-Range": "bytes 10-14/100", "Content-Length": "5"},
                    "content": b"abcde",
                    "url": url,
                    "raise_for_status": lambda self: None,
                },
            )()

    reader = Pan115PickcodeRangeReader(pickcode="pick-1", direct_client=DirectClient(), http_client=HttpClient())

    assert await reader.read_range(10, 5) == b"abcde"
