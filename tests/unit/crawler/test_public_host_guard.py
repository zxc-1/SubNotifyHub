from __future__ import annotations

import asyncio
from collections.abc import Callable

import httpx
import pytest

from crawler import cover_cache, public_host_guard
from crawler.public_host_guard import PublicHostTransport, guarded_async_client

_JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64


def _resolver(answers: dict[str, list[str]]):
    async def resolve(host: str, port: int) -> list[str]:  # noqa: ARG001
        return answers[host]

    return resolve


def _direct(monkeypatch: pytest.MonkeyPatch, answers: dict[str, list[str]], handler: Callable[[httpx.Request], httpx.Response]) -> list[httpx.Request]:
    """只替换网络层：DNS 应答和真正发出去的连接；地址校验、钉住 IP、逐跳复核走真实代码。"""
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    monkeypatch.setattr(public_host_guard, "_proxy_configured", lambda: False)
    monkeypatch.setattr(public_host_guard, "resolve_host", _resolver(answers))
    monkeypatch.setattr(public_host_guard, "_direct_transport", lambda: httpx.MockTransport(record))
    return seen


def _get(url: str) -> httpx.Response:
    async def run() -> httpx.Response:
        async with guarded_async_client(timeout=5.0, follow_redirects=True) as client:
            return await client.get(url)

    return asyncio.run(run())


@pytest.mark.parametrize("answer", ["127.0.0.1", "10.0.0.5", "172.17.0.2", "192.168.1.10", "169.254.169.254", "::1", "fd00::1", "::ffff:127.0.0.1"])
def test_names_that_resolve_to_internal_addresses_are_refused_before_connecting(monkeypatch: pytest.MonkeyPatch, answer: str) -> None:
    seen = _direct(monkeypatch, {"img.example": [answer]}, lambda _r: httpx.Response(200, content=_JPEG))

    with pytest.raises(httpx.ConnectError):
        _get("https://img.example/a.jpg")
    assert seen == []


def test_one_internal_answer_among_public_ones_is_enough_to_refuse(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _direct(monkeypatch, {"img.example": ["93.184.216.34", "127.0.0.1"]}, lambda _r: httpx.Response(200, content=_JPEG))

    with pytest.raises(httpx.ConnectError):
        _get("https://img.example/a.jpg")
    assert seen == []


@pytest.mark.parametrize("answer", ["93.184.216.34", "198.18.4.217"])
def test_public_and_fake_ip_answers_connect_to_the_vetted_address_with_the_original_host(monkeypatch: pytest.MonkeyPatch, answer: str) -> None:
    # 198.18.0.0/15 是 Surge / Clash fake-IP 段：生产容器和开发机所有域名都解析到这里，必须放行
    seen = _direct(monkeypatch, {"img.example": [answer]}, lambda _r: httpx.Response(200, content=_JPEG))

    response = _get("https://img.example/a.jpg")

    assert response.status_code == 200
    assert str(response.url) == "https://img.example/a.jpg"
    assert [r.url.host for r in seen] == [answer]
    assert seen[0].headers["host"] == "img.example"
    assert seen[0].extensions["sni_hostname"] == "img.example"


def test_ipv4_answer_is_preferred_when_both_families_resolve(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _direct(monkeypatch, {"img.example": ["2606:2800:220:1:248:1893:25c8:1946", "93.184.216.34"]}, lambda _r: httpx.Response(200))

    _get("https://img.example/a.jpg")

    assert [r.url.host for r in seen] == ["93.184.216.34"]


@pytest.mark.parametrize("url", ["https://198.18.0.1/a.jpg", "https://10.0.0.5/a.jpg", "http://2130706433/a.jpg", "http://0x7f.1/a.jpg"])
def test_literal_internal_ips_are_refused_even_in_the_fake_ip_range(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    # 只有 DNS 应答才可能是 fake-IP；URL 里直接写 198.18.x.x 没有正当理由
    seen = _direct(monkeypatch, {}, lambda _r: httpx.Response(200, content=_JPEG))

    with pytest.raises(httpx.ConnectError):
        _get(url)
    assert seen == []


def test_every_redirect_hop_is_vetted_again(monkeypatch: pytest.MonkeyPatch) -> None:
    answers = {"img.example": ["93.184.216.34"], "internal.example": ["10.0.0.5"]}
    seen = _direct(monkeypatch, answers, lambda _r: httpx.Response(302, headers={"location": "https://internal.example/x.jpg"}))

    with pytest.raises(httpx.ConnectError):
        _get("https://img.example/a.jpg")
    assert [r.headers["host"] for r in seen] == ["img.example"]


def test_with_a_proxy_the_resolved_answers_are_still_vetted(monkeypatch: pytest.MonkeyPatch) -> None:
    # 走代理时由代理解析、没法钉住 IP，但解析到内网的域名照样在发请求前拒绝
    monkeypatch.setattr(public_host_guard, "_proxy_configured", lambda: True)
    monkeypatch.setattr(public_host_guard, "resolve_host", _resolver({"localtest.example": ["127.0.0.1"]}))

    with pytest.raises(httpx.ConnectError):
        _get("https://localtest.example/a.jpg")


def test_transport_rejects_without_dns_when_host_is_an_internal_literal() -> None:
    async def run() -> None:
        async with httpx.AsyncClient(transport=PublicHostTransport(inner=httpx.MockTransport(lambda _r: httpx.Response(200)))) as client:
            await client.get("http://[::1]/a.jpg")

    with pytest.raises(httpx.ConnectError):
        asyncio.run(run())


def test_cover_download_goes_through_the_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    answers = {"internal.example": ["192.168.1.10"], "img.example": ["93.184.216.34"]}
    seen = _direct(monkeypatch, answers, lambda _r: httpx.Response(200, content=_JPEG, headers={"content-type": "image/jpeg"}))

    assert asyncio.run(cover_cache.download_image("https://internal.example/c.jpg")) is None
    assert seen == []
    assert asyncio.run(cover_cache.download_image("https://img.example/c.jpg", referer="https://sht.example/t/1")) == _JPEG
    assert [r.headers["host"] for r in seen] == ["img.example"]
    assert seen[0].headers["referer"] == "https://sht.example/t/1"
