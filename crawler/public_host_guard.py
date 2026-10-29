"""下载爬取内容里的图片地址时，只连公网主机。

图片 URL 来自论坛帖子和外部元数据，域名可能指向 127.0.0.1、容器网段或宿主机。这里在每次请求
（含每一跳重定向）发出前解析域名，任一应答落在回环 / 私网 / 链路本地等非公网地址就拒绝：
- 直连时把连接钉在校验过的地址上（URL 换成 IP，Host 头和 TLS SNI 仍用原域名），解析结果在
  校验和连接之间被换掉也连不过去。
- 配了 HTTP(S) 代理时由代理解析，钉不住地址，只在发请求前按本机解析结果拒绝。

198.18.0.0/15 只在 DNS 应答里放行：Surge / Clash 的 fake-IP 模式把所有域名都解析到这一段，
生产容器和开发机都是这样（2026-10-29 实测）。fake-IP 下真实地址由代理那边解析，这里看不到，
域名指向内网的情况要靠代理规则拦。URL 里直接写的 IP 不享受这个例外。
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
import urllib.request
from typing import Any

import httpx

_FAKE_IP_NET = ipaddress.ip_network("198.18.0.0/15")

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address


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


def _is_allowed_answer(ip: IPAddress) -> bool:
    return is_public_ip(ip) or (isinstance(ip, ipaddress.IPv4Address) and ip in _FAKE_IP_NET)


async def resolve_host(host: str, port: int) -> list[str]:
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as exc:
        raise httpx.ConnectError(f"cannot resolve {host}: {exc}") from exc
    return list(dict.fromkeys(str(info[4][0]) for info in infos))


async def vetted_address(host: str, port: int) -> str:
    """返回可以连接的地址；host 是非公网字面 IP，或解析结果里有任一非公网地址时抛 ConnectError。"""
    literal = literal_ip(host)
    if literal is not None:
        if not is_public_ip(literal):
            raise httpx.ConnectError(f"refusing non-public address {host}")
        return str(literal)
    answers = [ipaddress.ip_address(answer) for answer in await resolve_host(host, port)]
    if not answers:
        raise httpx.ConnectError(f"cannot resolve {host}")
    blocked = [str(ip) for ip in answers if not _is_allowed_answer(ip)]
    if blocked:
        raise httpx.ConnectError(f"refusing {host}: resolves to non-public {', '.join(blocked)}")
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
