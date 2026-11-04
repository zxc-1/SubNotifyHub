from __future__ import annotations

import asyncio
import base64
import ipaddress
import json
from collections.abc import Callable
from typing import Any

import httpcore
import httpx
import pytest

from crawler import cover_cache, public_host_guard
from crawler.public_host_guard import PublicHostTransport, guarded_async_client

_JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
_A, _AAAA, _CNAME = 1, 28, 5

DohRecords = dict[tuple[str, int], list[tuple[int, str, int]]]


def _doh(
    monkeypatch: pytest.MonkeyPatch, records: DohRecords, *, down: dict[str, int] | None = None, bodies: dict[str, bytes] | None = None
) -> list[tuple[str, str, int]]:
    """假的 DoH 服务（JSON 接口）：records[(域名, 类型)] = [(记录类型, 数据, TTL)]，没有的返回空应答。

    down[DoH 主机] = HTTP 状态码（>= 400）或 DNS Status（> 0），模拟这台不可用；bodies[DoH 主机] = 原样返回的应答体。
    返回 (DoH 主机, 域名, 类型) 的查询记录。
    """
    queries: list[tuple[str, str, int]] = []
    down = down or {}
    bodies = bodies or {}

    def answer(request: httpx.Request) -> httpx.Response:
        server = request.url.host
        name, rtype = request.url.params["name"], int(request.url.params["type"])
        queries.append((server, name, rtype))
        assert request.headers["accept"] == "application/dns-json"
        assert server in [httpx.URL(url).host for url in public_host_guard._DOH_SERVERS]
        if server in bodies:
            return httpx.Response(200, content=bodies[server])
        failure = down.get(server, 0)
        if failure >= 400:
            return httpx.Response(failure)
        body = {"Status": failure, "Answer": [{"name": name, "type": t, "TTL": ttl, "data": data} for t, data, ttl in records.get((name, rtype), [])]}
        return httpx.Response(200, content=json.dumps(body).encode(), headers={"content-type": "application/dns-json"})

    monkeypatch.setattr(public_host_guard, "_doh_transport", lambda: httpx.MockTransport(answer))
    return queries


def _clock(monkeypatch: pytest.MonkeyPatch, start: float = 1000.0) -> list[float]:
    now = [start]
    monkeypatch.setattr(public_host_guard, "_now", lambda: now[0])
    return now


def _resolver(answers: dict[str, list[str]]):
    async def resolve(host: str, port: int) -> list[str]:  # noqa: ARG001
        return answers[host]

    return resolve


def _proxy_env(monkeypatch: pytest.MonkeyPatch, **env: str) -> None:
    # 先清空再设：环境变量全空时 macOS 会读系统代理（开发机上是 Surge）
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "all_proxy", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)


def _direct(monkeypatch: pytest.MonkeyPatch, answers: dict[str, list[str]], handler: Callable[[httpx.Request], httpx.Response]) -> list[httpx.Request]:
    """只替换网络层：DNS 应答和真正发出去的连接；地址校验、钉住 IP、逐跳复核走真实代码。"""
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    _proxy_env(monkeypatch, NO_PROXY="*")
    monkeypatch.setattr(public_host_guard, "resolve_host", _resolver(answers))
    monkeypatch.setattr(public_host_guard, "_direct_transport", lambda: httpx.MockTransport(record))
    return seen


def _get(url: str) -> httpx.Response:
    async def run() -> httpx.Response:
        async with guarded_async_client(timeout=5.0, follow_redirects=True) as client:
            return await client.get(url)

    return asyncio.run(run())


@pytest.mark.parametrize(
    "answer",
    ["127.0.0.1", "10.0.0.5", "172.17.0.2", "192.168.1.10", "169.254.169.254", "::1", "fd00::1", "::ffff:127.0.0.1", "64:ff9b::7f00:1", "::7f00:1"],
)
def test_names_that_resolve_to_internal_addresses_are_refused_before_connecting(monkeypatch: pytest.MonkeyPatch, answer: str) -> None:
    seen = _direct(monkeypatch, {"img.example": [answer]}, lambda _r: httpx.Response(200, content=_JPEG))

    with pytest.raises(httpx.ConnectError):
        _get("https://img.example/a.jpg")
    assert seen == []


# IPv6 地址里嵌着 IPv4 时按真正连到的 IPv4 判断：Python 把 64:ff9b::/96 和 ::/96 里的地址都算成 is_global
@pytest.mark.parametrize(
    ("address", "public"),
    [
        ("64:ff9b::7f00:1", False),  # NAT64 嵌 127.0.0.1
        ("64:ff9b::a9fe:a9fe", False),  # NAT64 嵌 169.254.169.254
        ("64:ff9b::a00:5", False),  # NAT64 嵌 10.0.0.5
        ("64:ff9b::5db8:d822", True),  # DNS64 合成的公网地址照常放行
        ("64:ff9b:1::7f00:1", False),  # 本地 NAT64 前缀
        ("::7f00:1", False),  # 已废弃的 IPv4 兼容写法，没有正当的公网用途
        ("::5db8:d822", False),
        ("::ffff:93.184.216.34", True),
    ],
)
def test_embedded_ipv4_is_judged_by_the_ipv4_it_reaches(address: str, public: bool) -> None:
    assert public_host_guard.is_public_ip(ipaddress.ip_address(address)) is public


def test_one_internal_answer_among_public_ones_is_enough_to_refuse(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _direct(monkeypatch, {"img.example": ["93.184.216.34", "127.0.0.1"]}, lambda _r: httpx.Response(200, content=_JPEG))

    with pytest.raises(httpx.ConnectError):
        _get("https://img.example/a.jpg")
    assert seen == []


def test_public_answers_connect_to_the_vetted_address_with_the_original_host(monkeypatch: pytest.MonkeyPatch) -> None:
    queries = _doh(monkeypatch, {})
    seen = _direct(monkeypatch, {"img.example": ["93.184.216.34"]}, lambda _r: httpx.Response(200, content=_JPEG))

    response = _get("https://img.example/a.jpg")

    assert response.status_code == 200
    assert str(response.url) == "https://img.example/a.jpg"
    assert [r.url.host for r in seen] == ["93.184.216.34"]
    assert seen[0].headers["host"] == "img.example"
    assert seen[0].extensions["sni_hostname"] == "img.example"
    assert queries == []  # 本机解析出的就是真实地址，不查 DoH


# 198.18.0.0/15 是 Surge / Clash 的 fake-IP 段：生产容器和开发机所有域名都解析到这里（2026-10-29 实测），
# 真实地址要另查 DoH。localtest.me 这类公网 DNS 指向 127.0.0.1 的域名，本机看到的也只是 fake-IP。
@pytest.mark.parametrize(
    "records",
    [
        [(_A, "127.0.0.1", 300)],
        [(_A, "10.0.0.5", 300)],
        [(_A, "192.168.1.10", 300)],
        [(_A, "198.18.0.9", 300)],  # DoH 给出的 fake-IP 段也不放行
        [(_A, "93.184.216.34", 300), (_A, "127.0.0.1", 300)],
    ],
    ids=["loopback", "private", "lan", "fake_ip_range", "mixed"],
)
def test_fake_ip_answers_are_checked_against_real_dns_and_internal_targets_refused(
    monkeypatch: pytest.MonkeyPatch, records: list[tuple[int, str, int]]
) -> None:
    queries = _doh(monkeypatch, {("img.example", _A): records})
    seen = _direct(monkeypatch, {"img.example": ["198.18.4.218"]}, lambda _r: httpx.Response(200, content=_JPEG))

    with pytest.raises(httpx.ConnectError, match="refusing img.example"):
        _get("https://img.example/a.jpg")
    assert seen == []
    assert queries[0][1:] == ("img.example", _A)


def test_fake_ip_answers_connect_to_the_real_address_with_the_original_host(monkeypatch: pytest.MonkeyPatch) -> None:
    # 连到 DoH 校验过的真实地址：Surge 对直连真实 IP 不按 Host / SNI 改连（2026-10-30 实测），DNS 换答案也连不过去
    records = {("img.example", _A): [(_CNAME, "cdn.example.", 300), (_A, "93.184.216.34", 120)]}
    queries = _doh(monkeypatch, records)
    seen = _direct(monkeypatch, {"img.example": ["198.18.4.217"]}, lambda _r: httpx.Response(200, content=_JPEG))

    response = _get("https://img.example/a.jpg")

    assert response.status_code == 200
    assert [r.url.host for r in seen] == ["93.184.216.34"]
    assert seen[0].headers["host"] == "img.example"
    assert seen[0].extensions["sni_hostname"] == "img.example"
    assert queries == [(httpx.URL(public_host_guard._DOH_SERVERS[0]).host, "img.example", _A)]


@pytest.mark.parametrize("failure", [503, 2], ids=["http_503", "servfail"])
def test_fake_ip_answers_are_refused_when_no_doh_server_answers(monkeypatch: pytest.MonkeyPatch, failure: int) -> None:
    # 查不到真实地址就不连：fake-IP 本身说明不了目的地是哪里
    servers = [httpx.URL(url).host for url in public_host_guard._DOH_SERVERS]
    queries = _doh(monkeypatch, {("img.example", _A): [(_A, "93.184.216.34", 300)]}, down=dict.fromkeys(servers, failure))
    seen = _direct(monkeypatch, {"img.example": ["198.18.4.218"]}, lambda _r: httpx.Response(200, content=_JPEG))

    with pytest.raises(httpx.ConnectError, match="refusing img.example"):
        _get("https://img.example/a.jpg")
    assert seen == []
    assert [server for server, _name, _type in queries] == servers


def test_next_doh_server_is_tried_when_one_is_down(monkeypatch: pytest.MonkeyPatch) -> None:
    servers = [httpx.URL(url).host for url in public_host_guard._DOH_SERVERS]
    queries = _doh(monkeypatch, {("img.example", _A): [(_A, "93.184.216.34", 300)]}, down={servers[0]: 503})
    seen = _direct(monkeypatch, {"img.example": ["198.18.4.218"]}, lambda _r: httpx.Response(200, content=_JPEG))

    assert _get("https://img.example/a.jpg").status_code == 200
    assert [r.url.host for r in seen] == ["93.184.216.34"]
    assert [server for server, _name, _type in queries] == servers[:2]


@pytest.mark.parametrize(
    "body",
    [
        b"[]",
        b"<html>blocked</html>",
        b'{"Status": 0, "Answer": [{"type": 1, "TTL": 60, "data": "not-an-ip"}]}',
        b'{"Status": 0, "Answer": [{"type": 1, "TTL": 60}]}',
    ],
    ids=["json_array", "not_json", "bad_address", "missing_data"],
)
def test_malformed_doh_answers_move_on_to_the_next_server(monkeypatch: pytest.MonkeyPatch, body: bytes) -> None:
    servers = [httpx.URL(url).host for url in public_host_guard._DOH_SERVERS]
    queries = _doh(monkeypatch, {("img.example", _A): [(_A, "93.184.216.34", 300)]}, bodies={servers[0]: body})
    seen = _direct(monkeypatch, {"img.example": ["198.18.4.218"]}, lambda _r: httpx.Response(200, content=_JPEG))

    assert _get("https://img.example/a.jpg").status_code == 200
    assert [r.url.host for r in seen] == ["93.184.216.34"]
    assert [server for server, _name, _type in queries] == servers[:2]


def test_fake_ip_answers_fall_back_to_aaaa_when_the_name_has_no_a_record(monkeypatch: pytest.MonkeyPatch) -> None:
    records = {("v6.example", _AAAA): [(_AAAA, "2606:2800:220:1:248:1893:25c8:1946", 300)], ("loop6.example", _AAAA): [(_AAAA, "::1", 300)]}
    queries = _doh(monkeypatch, records)
    seen = _direct(monkeypatch, {"v6.example": ["198.18.4.220"], "loop6.example": ["198.18.4.221"]}, lambda _r: httpx.Response(200, content=_JPEG))

    assert _get("https://v6.example/a.jpg").status_code == 200
    with pytest.raises(httpx.ConnectError, match="refusing loop6.example"):
        _get("https://loop6.example/a.jpg")
    assert [r.url.host for r in seen] == ["2606:2800:220:1:248:1893:25c8:1946"]
    assert [(name, rtype) for _server, name, rtype in queries] == [("v6.example", _A), ("v6.example", _AAAA), ("loop6.example", _A), ("loop6.example", _AAAA)]


def test_real_dns_results_are_cached_for_the_clamped_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    # 阿里 DNS 常给 TTL 1 秒：缓存至少 30 秒，否则每张图都要先查一次 DoH
    now = _clock(monkeypatch)
    queries = _doh(monkeypatch, {("img.example", _A): [(_A, "93.184.216.34", 1)]})
    seen = _direct(monkeypatch, {"img.example": ["198.18.4.217"]}, lambda _r: httpx.Response(200, content=_JPEG))

    _get("https://img.example/a.jpg")
    now[0] += 29
    _get("https://img.example/b.jpg")
    assert len(queries) == 1
    now[0] += 2
    _get("https://img.example/c.jpg")
    assert len(queries) == 2
    assert [r.url.host for r in seen] == ["93.184.216.34"] * 3


def test_failed_real_dns_lookups_are_not_retried_for_every_image(monkeypatch: pytest.MonkeyPatch) -> None:
    now = _clock(monkeypatch)
    servers = [httpx.URL(url).host for url in public_host_guard._DOH_SERVERS]
    queries = _doh(monkeypatch, {}, down=dict.fromkeys(servers, 503))
    _direct(monkeypatch, {"img.example": ["198.18.4.217"]}, lambda _r: httpx.Response(200, content=_JPEG))

    for _ in range(3):
        with pytest.raises(httpx.ConnectError):
            _get("https://img.example/a.jpg")
    assert len(queries) == len(servers)
    now[0] += 31
    with pytest.raises(httpx.ConnectError):
        _get("https://img.example/a.jpg")
    assert len(queries) == 2 * len(servers)


def test_ipv4_answer_is_preferred_when_both_families_resolve(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = _direct(monkeypatch, {"img.example": ["2606:2800:220:1:248:1893:25c8:1946", "93.184.216.34"]}, lambda _r: httpx.Response(200))

    _get("https://img.example/a.jpg")

    assert [r.url.host for r in seen] == ["93.184.216.34"]


@pytest.mark.parametrize(
    "url",
    ["https://198.18.0.1/a.jpg", "https://10.0.0.5/a.jpg", "http://2130706433/a.jpg", "http://0x7f.1/a.jpg", "http://[64:ff9b::a9fe:a9fe]/a.jpg"],
)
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


class _Wire(httpcore.AsyncMockStream):
    """一条假 TCP 连接：按顺序回放 replies，记下连到哪、发了什么、TLS 握手用的 SNI。"""

    def __init__(self, peer: tuple[str, int], replies: list[bytes]) -> None:
        super().__init__(list(replies))
        self.peer = peer
        self.sent = b""
        self.sni: list[str | None] = []
        self.closed = False

    async def write(self, buffer: bytes, timeout: float | None = None) -> None:
        self.sent += buffer

    async def aclose(self) -> None:
        self.closed = True
        await super().aclose()

    async def start_tls(self, ssl_context: Any, server_hostname: str | None = None, timeout: float | None = None) -> httpcore.AsyncNetworkStream:
        self.sni.append(server_hostname)
        return self


def _wire(monkeypatch: pytest.MonkeyPatch, *replies: bytes) -> list[_Wire]:
    """只替换最底下的 TCP 连接；代理隧道、地址校验、钉住 IP 走真实代码。每条连接回放同一组 replies。"""
    wires: list[_Wire] = []

    async def connect_tcp(self: Any, host: str, port: int, **_: Any) -> _Wire:
        wires.append(_Wire((host, port), list(replies)))
        return wires[-1]

    monkeypatch.setattr(httpcore.AnyIOBackend, "connect_tcp", connect_tcp)
    return wires


_TUNNEL_OK = b"HTTP/1.1 200 Connection established\r\n\r\n"
_IMAGE_REPLY = b"HTTP/1.1 200 OK\r\ncontent-type: image/jpeg\r\ncontent-length: %d\r\n\r\n%b" % (len(_JPEG), _JPEG)


def _via_proxy(monkeypatch: pytest.MonkeyPatch, answers: dict[str, list[str]], *replies: bytes, **env: str) -> list[_Wire]:
    _proxy_env(monkeypatch, **(env or {"HTTP_PROXY": "http://127.0.0.1:6152", "HTTPS_PROXY": "http://127.0.0.1:6152"}))
    monkeypatch.setattr(public_host_guard, "resolve_host", _resolver(answers))
    return _wire(monkeypatch, *replies)


def test_with_a_proxy_the_resolved_answers_are_still_vetted(monkeypatch: pytest.MonkeyPatch) -> None:
    wires = _via_proxy(monkeypatch, {"localtest.example": ["127.0.0.1"]})

    with pytest.raises(httpx.ConnectError, match="refusing localtest.example"):
        _get("https://localtest.example/a.jpg")
    assert wires == []


def test_with_a_proxy_fake_ip_answers_are_checked_against_real_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    queries = _doh(monkeypatch, {("localtest.example", _A): [(_A, "127.0.0.1", 300)]})
    wires = _via_proxy(monkeypatch, {"localtest.example": ["198.18.4.218"]})

    with pytest.raises(httpx.ConnectError, match="refusing localtest.example"):
        _get("https://localtest.example/a.jpg")
    assert [(name, rtype) for _server, name, rtype in queries] == [("localtest.example", _A)]
    assert wires == []


@pytest.mark.parametrize(
    ("local_answer", "real_dns", "target"),
    [
        ("93.184.216.34", {}, "93.184.216.34:443"),
        ("198.18.4.217", {("img.example", _A): [(_A, "93.184.216.34", 300)]}, "93.184.216.34:443"),
        ("2606:2800:220:1:248:1893:25c8:1946", {}, "[2606:2800:220:1:248:1893:25c8:1946]:443"),
    ],
    ids=["public_answer", "fake_ip_answer", "ipv6_answer"],
)
def test_with_a_proxy_the_tunnel_is_opened_to_the_vetted_address(monkeypatch: pytest.MonkeyPatch, local_answer: str, real_dns: DohRecords, target: str) -> None:
    # CONNECT 写域名的话代理会自己再解析一次，攻击者的 DNS 这时改答 127.0.0.1（DNS rebinding）就绕过了校验
    _doh(monkeypatch, real_dns)
    wires = _via_proxy(monkeypatch, {"img.example": [local_answer]}, _TUNNEL_OK, _IMAGE_REPLY)

    response = _get("https://img.example/a.jpg")

    assert response.status_code == 200
    assert response.content == _JPEG
    assert str(response.url) == "https://img.example/a.jpg"
    assert [w.peer for w in wires] == [("127.0.0.1", 6152)]
    connect, _, tunneled = wires[0].sent.partition(b"\r\n\r\n")
    assert connect == f"CONNECT {target} HTTP/1.1\r\nHost: {target}".encode()
    assert wires[0].sni == ["img.example"]  # 隧道里的 TLS 仍按原域名握手、校验证书
    assert tunneled.startswith(b"GET /a.jpg HTTP/1.1\r\n")
    assert b"\r\nHost: img.example\r\n" in tunneled


def test_with_a_proxy_plain_http_is_tunneled_to_the_vetted_address_too(monkeypatch: pytest.MonkeyPatch) -> None:
    # 普通转发（GET http://IP/...）会让代理按 URL 里的 IP 改写 Host，虚拟主机就错了；所以 http 也走隧道
    wires = _via_proxy(monkeypatch, {"img.example": ["93.184.216.34"]}, _TUNNEL_OK, _IMAGE_REPLY)

    response = _get("http://img.example/a.jpg")

    assert response.status_code == 200
    assert [w.peer for w in wires] == [("127.0.0.1", 6152)]
    connect, _, tunneled = wires[0].sent.partition(b"\r\n\r\n")
    assert connect.startswith(b"CONNECT 93.184.216.34:80 HTTP/1.1\r\n")
    assert wires[0].sni == []
    assert tunneled.startswith(b"GET /a.jpg HTTP/1.1\r\n")
    assert b"\r\nHost: img.example\r\n" in tunneled


def test_with_a_proxy_a_refused_tunnel_is_a_proxy_error(monkeypatch: pytest.MonkeyPatch) -> None:
    wires = _via_proxy(monkeypatch, {"img.example": ["93.184.216.34"]}, b"HTTP/1.1 403 Forbidden\r\ncontent-length: 0\r\n\r\n")

    with pytest.raises(httpx.ProxyError, match="403"):
        _get("https://img.example/a.jpg")
    assert len(wires) == 1
    assert wires[0].sent.count(b"\r\n\r\n") == 1  # 只发了 CONNECT
    assert wires[0].sni == []
    assert wires[0].closed


@pytest.mark.parametrize(
    ("reply", "error"),
    [
        (b"", "closed the connection"),
        (b"HTTP/1.1 200 OK\r\nx-pad: " + b"a" * 20_000, "too long"),
        (b"SSH-2.0-OpenSSH_9.6\r\n\r\n", "bad proxy reply"),
        (b"HTTP/1.1 200 Connection established\r\n\r\n\x16\x03\x01", "before the tunnel was used"),
    ],
    ids=["closed_early", "endless_head", "not_http", "early_data"],
)
def test_with_a_proxy_a_broken_connect_reply_is_a_proxy_error(monkeypatch: pytest.MonkeyPatch, reply: bytes, error: str) -> None:
    wires = _via_proxy(monkeypatch, {"img.example": ["93.184.216.34"]}, reply)

    with pytest.raises(httpx.ProxyError, match=error):
        _get("https://img.example/a.jpg")
    assert wires[0].sni == []
    assert wires[0].closed


@pytest.mark.parametrize("env", [{"NO_PROXY": "*"}, {"HTTP_PROXY": "http://127.0.0.1:6152", "HTTPS_PROXY": "http://127.0.0.1:6152"}], ids=["direct", "proxy"])
def test_names_pinned_to_one_address_never_share_a_connection(monkeypatch: pytest.MonkeyPatch, env: dict[str, str]) -> None:
    # 同一个 CDN IP 上的两个域名：复用连接的话，第二个请求会走在为第一个域名握手的 TLS 上
    tunnel = (_TUNNEL_OK,) if "HTTPS_PROXY" in env else ()
    wires = _via_proxy(monkeypatch, {"a.example": ["93.184.216.34"], "b.example": ["93.184.216.34"]}, *tunnel, _IMAGE_REPLY, **env)

    async def run() -> None:
        async with guarded_async_client(timeout=5.0) as client:
            assert (await client.get("https://a.example/1.jpg")).status_code == 200
            assert (await client.get("https://b.example/2.jpg")).status_code == 200

    asyncio.run(run())
    assert [w.sni for w in wires] == [["a.example"], ["b.example"]]


def test_trust_env_false_ignores_the_proxy_but_still_pins(monkeypatch: pytest.MonkeyPatch) -> None:
    wires = _via_proxy(monkeypatch, {"img.example": ["93.184.216.34"]}, _IMAGE_REPLY)

    async def run() -> httpx.Response:
        async with guarded_async_client(timeout=5.0, trust_env=False) as client:
            return await client.get("https://img.example/a.jpg")

    assert asyncio.run(run()).status_code == 200
    assert [w.peer for w in wires] == [("93.184.216.34", 443)]


def test_with_a_proxy_credentials_go_to_the_proxy_only(monkeypatch: pytest.MonkeyPatch) -> None:
    proxy = "http://user:p%40ss@127.0.0.1:6152"
    wires = _via_proxy(monkeypatch, {"img.example": ["93.184.216.34"]}, _TUNNEL_OK, _IMAGE_REPLY, HTTP_PROXY=proxy, HTTPS_PROXY=proxy)

    assert _get("https://img.example/a.jpg").status_code == 200
    connect, _, tunneled = wires[0].sent.partition(b"\r\n\r\n")
    assert b"\r\nProxy-Authorization: Basic " + base64.b64encode(b"user:p@ss") + b"\r\n" in connect + b"\r\n"
    assert b"Proxy-Authorization" not in tunneled


def test_with_an_https_proxy_tls_to_the_proxy_uses_the_proxy_name(monkeypatch: pytest.MonkeyPatch) -> None:
    proxy = "https://proxy.example:8443"
    wires = _via_proxy(monkeypatch, {"img.example": ["93.184.216.34"]}, _TUNNEL_OK, _IMAGE_REPLY, HTTP_PROXY=proxy, HTTPS_PROXY=proxy)

    assert _get("https://img.example/a.jpg").status_code == 200
    assert [w.peer for w in wires] == [("proxy.example", 8443)]
    assert wires[0].sni == ["proxy.example", "img.example"]
    assert wires[0].sent.startswith(b"CONNECT 93.184.216.34:443 HTTP/1.1\r\n")


def test_proxy_transport_refuses_to_build_when_httpx_no_longer_keeps_its_pool_in_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    # 钉住地址靠替换 httpx 内部的 self._pool。哪天 httpx 改了属性名，替换就落空：请求会走 httpx 自己的连接池，
    # CONNECT 写回域名、代理重新解析。这时要当场报错，不能悄悄放行
    real_init = httpx.AsyncHTTPTransport.__init__

    def _renamed_pool(self: httpx.AsyncHTTPTransport, *args: Any, **kwargs: Any) -> None:
        real_init(self, *args, **kwargs)
        self._connection_pool = self.__dict__.pop("_pool")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "__init__", _renamed_pool)

    with pytest.raises(RuntimeError, match="httpx"):
        public_host_guard._PinnedProxyTransport(httpx.Proxy("http://127.0.0.1:6152"))


def test_proxy_transport_pool_uses_the_tunnel_backend() -> None:
    transport = public_host_guard._PinnedProxyTransport(httpx.Proxy("http://127.0.0.1:6152"))

    assert isinstance(transport._pool, httpcore.AsyncConnectionPool)
    assert isinstance(transport._pool._network_backend, public_host_guard._ProxyTunnelBackend)


def test_hosts_excluded_by_no_proxy_still_connect_to_the_vetted_address(monkeypatch: pytest.MonkeyPatch) -> None:
    proxy = "http://127.0.0.1:6152"
    wires = _via_proxy(monkeypatch, {"img.example": ["93.184.216.34"]}, _IMAGE_REPLY, HTTP_PROXY=proxy, HTTPS_PROXY=proxy, NO_PROXY="img.example")

    assert _get("https://img.example/a.jpg").status_code == 200
    assert [w.peer for w in wires] == [("93.184.216.34", 443)]
    assert wires[0].sni == ["img.example"]
    assert b"\r\nHost: img.example\r\n" in wires[0].sent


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
