"""下载爬取内容里的图片地址时，只连公网主机。

图片 URL 来自论坛帖子和外部元数据，域名可能指向 127.0.0.1、容器网段或宿主机。这里在每次请求
（含每一跳重定向）发出前解析域名，任一应答落在回环 / 私网 / 链路本地等非公网地址就拒绝，并把连接钉在
校验过的地址上（URL 换成 IP，Host 头和 TLS SNI 仍用原域名），解析结果在校验和连接之间被换掉也连不过去：
- 直连时直接连这个地址。
- 配了 HTTP(S) 代理时，http 和 https 都经 CONNECT 隧道，CONNECT 写这个地址而不是域名，代理没有机会
  再解析一次；NO_PROXY 排除的主机按直连处理。

198.18.0.0/15 是 Surge / Clash 的 fake-IP 段：生产容器和开发机所有域名都解析到这一段（2026-10-29 实测），
本机解析看不出真实目的地。应答里出现这一段时，改向公网 DoH 查真实地址，同样逐个校验，查不到就拒绝；
直连和走代理都钉在查到的真实地址上（Surge 对直连真实 IP 不按 Host / SNI 改连，2026-10-30 实测）。
URL 里直接写的 fake-IP 段地址一律拒绝。
"""

from __future__ import annotations

import asyncio
import base64
import ipaddress
import socket
import time
from dataclasses import dataclass
from typing import Any

import httpcore
import httpx

# 与 httpx trust_env 读代理的规则一致（环境变量、NO_PROXY，macOS 上还有系统代理设置）。传了 transport 的
# AsyncClient 不再自己读代理，这里按同一份结果挂载。
from httpx._utils import get_environment_proxies

_FAKE_IP_NET = ipaddress.ip_network("198.18.0.0/15")
# IPv6 里嵌 IPv4 的两段，Python 的 is_global 都按 IPv6 判成公网：
# NAT64 / DNS64 的 64:ff9b::/96 经网关连到末 32 位的 IPv4（64:ff9b::7f00:1 就是 127.0.0.1），按那个 IPv4 判断；
# ::/96 是已废弃的 IPv4 兼容写法（含 :: 和 ::1），没有正当的公网用途，整段拒绝。
_NAT64_NET = ipaddress.ip_network("64:ff9b::/96")
_IPV4_COMPAT_NET = ipaddress.ip_network("::/96")

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address

# 只在本机解析落到 fake-IP 段时才查，会把图片域名发给这几家公共 DNS。写 IP 字面量、直连不走代理：
# 本机 DNS 正是 fake-IP，不能拿它解析 DoH 服务自己的域名。按顺序试，一台不可用换下一台。
_DOH_SERVERS = ("https://1.1.1.1/dns-query", "https://8.8.8.8/resolve", "https://223.5.5.5/resolve")
_DOH_TIMEOUT = httpx.Timeout(3.0)
# 阿里 DNS 常给 TTL 1 秒：不设下限的话每张图都要先查一次 DoH
_DOH_TTL_MIN, _DOH_TTL_MAX = 30.0, 300.0
_DOH_FAILURE_TTL = 30.0
_DOH_CACHE_MAX = 512
_DNS_A, _DNS_AAAA = 1, 28


@dataclass(frozen=True)
class _RealDns:
    expires: float
    addresses: tuple[IPAddress, ...] = ()
    error: str = ""


_real_dns_cache: dict[str, _RealDns] = {}


def literal_ip(host: str) -> IPAddress | None:
    """host 是 IP 字面量时返回地址；含 inet_aton 认的十进制 / 十六进制 / 省略段写法（2130706433、0x7f.1）。"""
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        try:
            return ipaddress.IPv4Address(socket.inet_aton(host))
        except OSError:
            return None


def is_public_ip(ip: IPAddress) -> bool:
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        elif ip in _NAT64_NET:
            ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        elif ip in _IPV4_COMPAT_NET:
            return False
    return ip.is_global and not ip.is_multicast


def _is_fake_ip(ip: IPAddress) -> bool:
    return isinstance(ip, ipaddress.IPv4Address) and ip in _FAKE_IP_NET


async def resolve_host(host: str, port: int) -> list[str]:
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as exc:
        raise httpx.ConnectError(f"cannot resolve {host}: {exc}") from exc
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


def _now() -> float:
    return time.monotonic()


def _doh_transport() -> httpx.AsyncBaseTransport:
    return httpx.AsyncHTTPTransport()


def _parse_doh_answer(data: Any, rtype: int) -> tuple[list[IPAddress], float]:
    """DoH JSON 应答里 rtype 类型的地址和最小 TTL；Status 非 0 或格式不对时抛 ValueError / TypeError / KeyError / AttributeError。"""
    if data.get("Status") != 0:
        raise ValueError(f"dns status {data.get('Status')}")
    records = [record for record in data.get("Answer") or [] if record.get("type") == rtype]
    addresses = [ipaddress.ip_address(str(record["data"])) for record in records]
    ttl = min((float(record["TTL"]) for record in records), default=_DOH_TTL_MIN)
    return addresses, ttl


async def _doh_lookup(host: str) -> tuple[list[IPAddress], float]:
    """按顺序问 DoH，先查 A，没有再查 AAAA；所有服务都失败时抛 ConnectError。"""
    reasons: list[str] = []
    async with httpx.AsyncClient(transport=_doh_transport(), timeout=_DOH_TIMEOUT, trust_env=False, headers={"accept": "application/dns-json"}) as client:
        for server in _DOH_SERVERS:
            addresses: list[IPAddress] = []
            ttl = _DOH_TTL_MIN
            try:
                for rtype in (_DNS_A, _DNS_AAAA):
                    response = await client.get(server, params={"name": host, "type": str(rtype)})
                    response.raise_for_status()
                    addresses, ttl = _parse_doh_answer(response.json(), rtype)
                    if addresses:
                        break
            except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError) as exc:
                reasons.append(f"{httpx.URL(server).host}: {type(exc).__name__}")
                continue
            return addresses, ttl
    raise httpx.ConnectError(f"refusing {host}: resolves to fake-IP and DoH lookup failed ({'; '.join(reasons)})")


def _remember(host: str, entry: _RealDns) -> None:
    _real_dns_cache.pop(host, None)
    if len(_real_dns_cache) >= _DOH_CACHE_MAX:
        _real_dns_cache.pop(next(iter(_real_dns_cache)))
    _real_dns_cache[host] = entry


async def _real_addresses(host: str) -> tuple[IPAddress, ...]:
    """fake-IP 背后的真实地址：经 DoH 查询并逐个校验，结果（含失败）按 TTL 缓存。"""
    cached = _real_dns_cache.get(host)
    if cached is not None and cached.expires > _now():
        if cached.error:
            raise httpx.ConnectError(cached.error)
        return cached.addresses
    try:
        addresses, ttl = await _doh_lookup(host)
        if not addresses:
            raise httpx.ConnectError(f"refusing {host}: resolves to fake-IP and DoH has no address")
        blocked = [str(ip) for ip in addresses if not is_public_ip(ip)]
        if blocked:
            raise httpx.ConnectError(f"refusing {host}: real DNS answer is non-public {', '.join(blocked)}")
    except httpx.ConnectError as exc:
        _remember(host, _RealDns(expires=_now() + _DOH_FAILURE_TTL, error=str(exc)))
        raise
    _remember(host, _RealDns(expires=_now() + min(max(ttl, _DOH_TTL_MIN), _DOH_TTL_MAX), addresses=tuple(addresses)))
    return tuple(addresses)


async def vetted_address(host: str, port: int) -> str:
    """返回可以连接的地址（解析到 fake-IP 段时换成 DoH 查到的真实地址）；host 是非公网字面 IP，
    或解析结果里有任一非公网地址时抛 ConnectError。"""
    literal = literal_ip(host)
    if literal is not None:
        if not is_public_ip(literal):
            raise httpx.ConnectError(f"refusing non-public address {host}")
        return str(literal)
    answers = [ipaddress.ip_address(answer) for answer in await resolve_host(host, port)]
    if not answers:
        raise httpx.ConnectError(f"cannot resolve {host}")
    blocked = [str(ip) for ip in answers if not (is_public_ip(ip) or _is_fake_ip(ip))]
    if blocked:
        raise httpx.ConnectError(f"refusing {host}: resolves to non-public {', '.join(blocked)}")
    if any(_is_fake_ip(ip) for ip in answers):
        answers = list(await _real_addresses(host))
    return str(next((ip for ip in answers if isinstance(ip, ipaddress.IPv4Address)), answers[0]))


def _host_and_port(url: httpx.URL) -> tuple[str, int]:
    return url.raw_host.decode("ascii"), url.port or (443 if url.scheme == "https" else 80)


class PublicHostTransport(httpx.AsyncBaseTransport):
    """每个请求先校验地址，再把连接钉在这个地址上；inner 是直连或代理隧道。"""

    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self._inner = inner

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        host, port = _host_and_port(request.url)
        address = await vetted_address(host, port)
        pinned = httpx.Request(
            request.method,
            request.url.copy_with(host=address),
            headers=request.headers,
            stream=request.stream,
            extensions={**request.extensions, "sni_hostname": host},
        )
        return await self._inner.handle_async_request(pinned)

    async def aclose(self) -> None:
        await self._inner.aclose()


# 不复用连接：不同域名钉到同一个 IP 时，不能拿着为别的 SNI 握手的 TLS 连接发请求
_NO_KEEPALIVE = httpx.Limits(max_keepalive_connections=0)
_CONNECT_REPLY_MAX = 16 * 1024


def _direct_transport() -> httpx.AsyncBaseTransport:
    return httpx.AsyncHTTPTransport(limits=_NO_KEEPALIVE)


def _connect_request(host: str, port: int, auth: tuple[str, str] | None) -> bytes:
    target = f"[{host}]:{port}" if ":" in host else f"{host}:{port}"
    lines = [f"CONNECT {target} HTTP/1.1", f"Host: {target}"]
    if auth is not None:
        lines.append("Proxy-Authorization: Basic " + base64.b64encode(f"{auth[0]}:{auth[1]}".encode()).decode("ascii"))
    return ("\r\n".join(lines) + "\r\n\r\n").encode("utf-8")


async def _read_connect_reply(stream: httpcore.AsyncNetworkStream, timeout: float | None) -> None:
    """读完代理对 CONNECT 的应答头；不是 2xx 时抛 ProxyError。"""
    head = b""
    while b"\r\n\r\n" not in head:
        chunk = await stream.read(4096, timeout=timeout)
        if not chunk:
            raise httpcore.ProxyError("proxy closed the connection before answering CONNECT")
        head += chunk
        if len(head) > _CONNECT_REPLY_MAX:
            raise httpcore.ProxyError("proxy reply to CONNECT is too long")
    head, _, early = head.partition(b"\r\n\r\n")
    status_line = head.split(b"\r\n", 1)[0].decode("latin-1")
    parts = status_line.split(" ", 2)
    if len(parts) < 2 or not parts[0].startswith("HTTP/") or not parts[1].isdigit():
        raise httpcore.ProxyError(f"bad proxy reply to CONNECT: {status_line[:80]!r}")
    if not 200 <= int(parts[1]) < 300:
        raise httpcore.ProxyError(" ".join(parts[1:]))
    if early:
        # TLS 和 HTTP 都是客户端先发：隧道建好前代理就送来数据，说明它没按协议走
        raise httpcore.ProxyError("proxy sent data before the tunnel was used")


class _ProxyTunnelBackend(httpcore.AsyncNetworkBackend):
    """把「连 host:port」换成「连代理，CONNECT host:port」。连接池把隧道当普通 TCP 连接用，
    TLS（SNI 用请求里的 sni_hostname）和 Host 头照旧按原域名走。"""

    def __init__(self, proxy: httpx.Proxy) -> None:
        self._inner = httpcore.AnyIOBackend()
        self._proxy_host = proxy.url.raw_host.decode("ascii")
        self._proxy_port = proxy.url.port or (443 if proxy.url.scheme == "https" else 80)
        self._proxy_tls = httpx.create_ssl_context() if proxy.url.scheme == "https" else None
        self._auth = proxy.auth

    async def connect_tcp(self, host: str, port: int, timeout: float | None = None, **kwargs: Any) -> httpcore.AsyncNetworkStream:
        stream = await self._inner.connect_tcp(self._proxy_host, self._proxy_port, timeout=timeout, **kwargs)
        try:
            if self._proxy_tls is not None:
                stream = await stream.start_tls(self._proxy_tls, server_hostname=self._proxy_host, timeout=timeout)
            await stream.write(_connect_request(host, port, self._auth), timeout=timeout)
            await _read_connect_reply(stream, timeout)
        except BaseException:
            await stream.aclose()
            raise
        return stream

    async def connect_unix_socket(self, path: str, timeout: float | None = None, **kwargs: Any) -> httpcore.AsyncNetworkStream:
        raise httpcore.ConnectError("unix sockets are not tunneled through a proxy")

    async def sleep(self, seconds: float) -> None:
        await self._inner.sleep(seconds)


class _PinnedProxyTransport(httpx.AsyncHTTPTransport):
    """经 HTTP(S) 代理连 PublicHostTransport 换好的地址：CONNECT 写 IP，TLS 和 Host 用原域名。

    httpx 自带的代理隧道 CONNECT 目标和 TLS SNI 取同一个 host：URL 换成 IP 后 SNI 也成了 IP（证书校验不过），
    普通转发又会让代理按 URL 里的 IP 改写 Host。所以只换掉最底下的网络层，其余（异常映射、响应流）沿用 httpx。
    """

    def __init__(self, proxy: httpx.Proxy) -> None:
        ssl_context = httpx.create_ssl_context()
        super().__init__(verify=ssl_context, limits=_NO_KEEPALIVE)
        # 替换的是 httpx 内部属性（0.28 叫 _pool）。升级后改了名，赋值会落空，请求走 httpx 自己的池、
        # CONNECT 写回域名，地址就没钉住；这时宁可建不出客户端也不放行
        if not isinstance(self.__dict__.get("_pool"), httpcore.AsyncConnectionPool):
            raise RuntimeError("httpx.AsyncHTTPTransport no longer keeps its connection pool in _pool; refusing to build an unpinned proxy transport")
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=ssl_context,
            max_connections=_NO_KEEPALIVE.max_connections,
            max_keepalive_connections=_NO_KEEPALIVE.max_keepalive_connections,
            keepalive_expiry=_NO_KEEPALIVE.keepalive_expiry,
            network_backend=_ProxyTunnelBackend(proxy),
        )


def _proxy_transport(url: str) -> httpx.AsyncBaseTransport:
    proxy = httpx.Proxy(url)
    if proxy.url.scheme in ("http", "https"):
        return _PinnedProxyTransport(proxy)
    # SOCKS：httpcore 的 SOCKS 连接会用请求里的 sni_hostname，URL 换成 IP 后本来就钉住了
    return httpx.AsyncHTTPTransport(proxy=proxy, limits=_NO_KEEPALIVE)


def guarded_async_client(**kwargs: Any) -> httpx.AsyncClient:
    """只连公网主机的 AsyncClient；参数原样交给 httpx.AsyncClient（不要传 transport / mounts / proxy）。"""
    proxies = get_environment_proxies() if kwargs.get("trust_env", True) else {}
    # NO_PROXY 排除的主机挂 None：httpx 退回 transport，也就是下面钉住地址的直连
    mounts = {pattern: None if url is None else PublicHostTransport(_proxy_transport(url)) for pattern, url in proxies.items()}
    return httpx.AsyncClient(transport=PublicHostTransport(_direct_transport()), mounts=mounts, **kwargs)


__all__ = ["PublicHostTransport", "guarded_async_client", "is_public_ip", "literal_ip", "resolve_host", "vetted_address"]
