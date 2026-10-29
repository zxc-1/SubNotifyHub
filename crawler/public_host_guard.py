"""下载爬取内容里的图片地址时，只连公网主机。

图片 URL 来自论坛帖子和外部元数据，域名可能指向 127.0.0.1、容器网段或宿主机。这里在每次请求
（含每一跳重定向）发出前解析域名，任一应答落在回环 / 私网 / 链路本地等非公网地址就拒绝：
- 直连时把连接钉在校验过的地址上（URL 换成 IP，Host 头和 TLS SNI 仍用原域名），解析结果在
  校验和连接之间被换掉也连不过去。
- 配了 HTTP(S) 代理时由代理解析，钉不住地址，只在发请求前按解析结果拒绝。

198.18.0.0/15 是 Surge / Clash 的 fake-IP 段：生产容器和开发机所有域名都解析到这一段（2026-10-29 实测），
本机解析看不出真实目的地。应答里出现这一段时，改向公网 DoH 查真实地址，同样逐个校验，查不到就拒绝；
直连时钉在查到的真实地址上（Surge 对直连真实 IP 不按 Host / SNI 改连，2026-10-30 实测）。
URL 里直接写的 fake-IP 段地址一律拒绝。
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
import time
import urllib.request
from dataclasses import dataclass
from typing import Any

import httpx

_FAKE_IP_NET = ipaddress.ip_network("198.18.0.0/15")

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
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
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
    """直连：每个请求先校验地址，再把连接钉在这个地址上。"""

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


def _direct_transport() -> httpx.AsyncBaseTransport:
    # 不复用连接：不同域名钉到同一个 IP 时，不能拿着为别的 SNI 握手的 TLS 连接发请求
    return httpx.AsyncHTTPTransport(limits=httpx.Limits(max_keepalive_connections=0))


def _proxy_configured() -> bool:
    # 与 httpx trust_env 读到的一致：环境变量，macOS 上还有系统代理设置
    return any(urllib.request.getproxies().get(key) for key in ("http", "https", "all"))


async def _refuse_internal_answers(request: httpx.Request) -> None:
    await vetted_address(*_host_and_port(request.url))


def guarded_async_client(**kwargs: Any) -> httpx.AsyncClient:
    """只连公网主机的 AsyncClient；参数原样交给 httpx.AsyncClient（不要传 transport）。"""
    if _proxy_configured():
        return httpx.AsyncClient(event_hooks={"request": [_refuse_internal_answers]}, **kwargs)
    return httpx.AsyncClient(transport=PublicHostTransport(_direct_transport()), **kwargs)


__all__ = ["PublicHostTransport", "guarded_async_client", "is_public_ip", "literal_ip", "resolve_host", "vetted_address"]
