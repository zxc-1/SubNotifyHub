from __future__ import annotations

import asyncio
import base64
from collections.abc import AsyncIterator, Callable

import httpx
import pytest

from crawler import forum_image_mirrors, preview_images
from crawler.preview_images import fetch_preview_image, is_fetchable_image_url, sniff_image_type

_TINY_PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
_JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64


@pytest.fixture(autouse=True)
def _fresh_preference(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(forum_image_mirrors, "_preferred_hosts", {})


def _serve(monkeypatch: pytest.MonkeyPatch, handler: Callable[[httpx.Request], httpx.Response]) -> list[httpx.Request]:
    """只替换网络层：请求交给 handler 应答，重定向校验、大小上限、魔数判定都走真实代码。"""
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    real_client = preview_images._http_client
    monkeypatch.setattr(preview_images, "_http_client", lambda: real_client(transport=httpx.MockTransport(record)))
    return seen


def _fetch(url: str, referer: str | None = "https://sht.example/t/1"):
    return asyncio.run(fetch_preview_image(url, referer=referer))


def test_fetch_sends_referer_and_types_body_by_magic_bytes(monkeypatch: pytest.MonkeyPatch) -> None:
    # 上游谎报 content-type 也无妨：返回的类型以魔数为准
    seen = _serve(monkeypatch, lambda _r: httpx.Response(200, content=_TINY_PNG, headers={"content-type": "text/plain"}))

    image = _fetch("https://imgfor80.me/images/a.jpg")

    assert image is not None
    assert image.mime == "image/png"
    assert image.data == _TINY_PNG
    assert [str(r.url) for r in seen] == ["https://imgfor80.me/images/a.jpg"]
    assert seen[0].headers["referer"] == "https://sht.example/t/1"
    # 只声明认得出魔数的格式：声明了 avif 而上游真按 avif 返回，就会被当成非图片丢掉
    assert "avif" not in seen[0].headers["accept"]


@pytest.mark.parametrize(
    "body",
    [b"<!DOCTYPE html><html><body>login</body></html>", b'<svg xmlns="http://www.w3.org/2000/svg"></svg>', b""],
)
def test_non_bitmap_bodies_are_rejected_even_with_an_image_content_type(monkeypatch: pytest.MonkeyPatch, body: bytes) -> None:
    _serve(monkeypatch, lambda _r: httpx.Response(200, content=body, headers={"content-type": "image/jpeg"}))
    assert _fetch("https://imgfor80.me/images/a.jpg") is None


def test_error_status_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    _serve(monkeypatch, lambda _r: httpx.Response(403, content=_JPEG))
    assert _fetch("https://imgfor80.me/images/a.jpg") is None


def test_body_over_the_size_cap_is_rejected_by_declared_length(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(preview_images, "PREVIEW_MAX_BYTES", 32)
    _serve(monkeypatch, lambda _r: httpx.Response(200, content=_JPEG))
    assert _fetch("https://imgfor80.me/images/a.jpg") is None


def test_body_over_the_size_cap_is_rejected_while_streaming(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(preview_images, "PREVIEW_MAX_BYTES", 32)

    async def chunks() -> AsyncIterator[bytes]:
        yield _JPEG[:16]
        for _ in range(8):
            yield b"\x00" * 16

    # 不带 Content-Length（分块传输），只能边读边数
    _serve(monkeypatch, lambda _r: httpx.Response(200, content=chunks()))
    assert _fetch("https://imgfor80.me/images/a.jpg") is None


@pytest.mark.parametrize(
    "location",
    [
        "http://127.0.0.1:18001/admin/api/config",
        "http://localhost/",
        "http://[::1]/",
        "http://192.168.1.10/x.jpg",
        "http://169.254.169.254/latest/meta-data/",
        "http://2130706433/",
        "file:///etc/passwd",
    ],
)
def test_redirect_to_a_private_or_non_http_target_is_not_followed(monkeypatch: pytest.MonkeyPatch, location: str) -> None:
    seen = _serve(monkeypatch, lambda _r: httpx.Response(302, headers={"location": location}))

    assert _fetch("https://imgfor80.me/images/a.jpg") is None
    assert len(seen) == 1


def test_relative_redirect_on_a_public_host_is_followed_with_the_same_referer(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/old.jpg":
            return httpx.Response(301, headers={"location": "/new.jpg"})
        return httpx.Response(200, content=_JPEG)

    seen = _serve(monkeypatch, handler)

    image = _fetch("https://i.imgur.com/old.jpg")
    assert image is not None and image.mime == "image/jpeg"
    assert [str(r.url) for r in seen] == ["https://i.imgur.com/old.jpg", "https://i.imgur.com/new.jpg"]
    assert seen[1].headers["referer"] == "https://sht.example/t/1"


def test_redirect_chains_are_capped(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _serve(monkeypatch, lambda r: httpx.Response(302, headers={"location": f"/hop{len(r.url.path)}.jpg"}))

    assert _fetch("https://i.imgur.com/start.jpg") is None
    assert len(seen) == preview_images._MAX_REDIRECTS + 1


def test_unreachable_forum_host_falls_back_to_a_mirror_and_remembers_it(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "tu.ymawv.la":
            raise httpx.ConnectError("connection reset", request=request)
        return httpx.Response(200, content=_JPEG)

    seen = _serve(monkeypatch, handler)

    image = _fetch("https://tu.ymawv.la/tupian/forum/a.jpg")
    assert image is not None
    assert [r.url.host for r in seen] == ["tu.ymawv.la", "tu.ewrewej.la"]

    seen.clear()
    assert _fetch("https://tu.ymawv.la/tupian/forum/b.jpg") is not None
    assert [r.url.host for r in seen] == ["tu.ewrewej.la"]


def test_all_mirrors_failing_returns_none(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    seen = _serve(monkeypatch, handler)

    assert _fetch("https://tu.ymawv.la/tupian/forum/a.jpg") is None
    assert [r.url.host for r in seen] == ["tu.ymawv.la", "tu.ewrewej.la", "tu.ldkms.la"]


@pytest.mark.parametrize(
    ("url", "ok"),
    [
        ("https://imgfor80.me/images/a.jpg", True),
        ("http://tu.ymawv.la:8080/tupian/a.jpg", True),
        ("javascript:alert(1)", False),
        ("data:image/png;base64,AAAA", False),
        ("ftp://example.com/a.jpg", False),
        ("https://user:pw@example.com/a.jpg", False),
        ("https://LOCALHOST./a.jpg", False),
        ("https://foo.localhost/a.jpg", False),
        ("http://10.0.0.8/a.jpg", False),
        ("http://0.0.0.0/a.jpg", False),
        ("http://[::ffff:127.0.0.1]/a.jpg", False),
        ("http://[64:ff9b::7f00:1]/a.jpg", False),
        ("http://[::7f00:1]/a.jpg", False),
        ("http://0x7f.1/a.jpg", False),
        ("https://example.com:99999/a.jpg", False),
        ("https:///a.jpg", False),
        ("", False),
    ],
)
def test_is_fetchable_image_url(url: str, ok: bool) -> None:
    assert is_fetchable_image_url(url) is ok


@pytest.mark.parametrize(
    ("head", "mime"),
    [
        (b"\xff\xd8\xff\xdb", "image/jpeg"),
        (b"\x89PNG\r\n\x1a\n", "image/png"),
        (b"GIF89a", "image/gif"),
        (b"GIF87a", "image/gif"),
        (b"RIFF\x00\x00\x00\x00WEBPVP8 ", "image/webp"),
        (b"RIFF\x00\x00\x00\x00WAVEfmt ", None),
        (b"<svg", None),
        (b"", None),
    ],
)
def test_sniff_image_type(head: bytes, mime: str | None) -> None:
    assert sniff_image_type(head) == mime
