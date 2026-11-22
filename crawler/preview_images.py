"""服务端抓取帖子预览图，供 ``/admin/crawler/api/posters/{id}/preview`` 代理。

浏览器直连预览图经常失败：最大的图床 tu.ymawv.la 域名不可达（见 forum_image_mirrors），个别站点还有防盗链。
这里在服务端带帖子 referer 下载、按镜像依次重试，只把魔数确认是位图的字节交给浏览器。

入参 URL 来自爬取内容（不可信）：只接受 http(s)，拒绝 userinfo、localhost 和私网/回环/链路本地等字面 IP，
重定向手动跟随并逐跳复核；域名解析到非公网地址的由 public_host_guard 在连接前拒绝。
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx

from core.logging import get_biz_logger
from crawler.cover_cache import fetch_timeout, user_agent
from crawler.forum_image_mirrors import mirror_candidates, remember_good_host
from crawler.public_host_guard import guarded_async_client, is_public_ip, literal_ip

biz = get_biz_logger(__name__)

PREVIEW_MAX_BYTES = 15 * 1024 * 1024
_MAX_REDIRECTS = 3
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
# 只声明 sniff_image_type 认得的格式，免得 CDN 按 Accept 协商返回 avif 后被当成非图片丢掉
_ACCEPT = "image/webp,image/png,image/jpeg,image/gif;q=0.9,*/*;q=0.5"


@dataclass(frozen=True, slots=True)
class PreviewImage:
    data: bytes
    mime: str


def sniff_image_type(head: bytes) -> str | None:
    """按魔数识别位图类型。SVG / HTML 等文本格式一律不认：它们在同源下被直接打开时能执行脚本。"""
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return None


def _is_public_host(host: str) -> bool:
    host = host.rstrip(".").lower()
    if not host or host == "localhost" or host.endswith(".localhost"):
        return False
    ip = literal_ip(host)
    return ip is None or is_public_ip(ip)


def is_fetchable_image_url(url: str) -> bool:
    """只接受指向公网主机的 http(s) URL。"""
    try:
        parts = urlsplit(str(url or "").strip())
        _ = parts.port  # 端口越界时这里抛 ValueError
    except ValueError:
        return False
    if parts.scheme.lower() not in ("http", "https"):
        return False
    if parts.username is not None or parts.password is not None:
        return False
    return _is_public_host(parts.hostname or "")


def _http_client(*, transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
    timeout = httpx.Timeout(fetch_timeout(), connect=fetch_timeout())
    if transport is not None:
        return httpx.AsyncClient(timeout=timeout, follow_redirects=False, transport=transport)
    return guarded_async_client(timeout=timeout, follow_redirects=False)


async def _read_image(response: httpx.Response) -> PreviewImage | None:
    declared = response.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > PREVIEW_MAX_BYTES:
        return None
    body = bytearray()
    async for chunk in response.aiter_bytes():
        body.extend(chunk)
        if len(body) > PREVIEW_MAX_BYTES:
            return None
    mime = sniff_image_type(bytes(body[:12]))
    return PreviewImage(data=bytes(body), mime=mime) if mime else None


async def _fetch_once(client: httpx.AsyncClient, url: str, referer: str | None) -> PreviewImage | None:
    headers = {"User-Agent": user_agent(), "Accept": _ACCEPT}
    if referer:
        headers["Referer"] = referer
    current = url
    for _ in range(_MAX_REDIRECTS + 1):
        if not is_fetchable_image_url(current):
            return None
        async with client.stream("GET", current, headers=headers) as response:
            if response.status_code in _REDIRECT_STATUSES:
                location = response.headers.get("location", "")
                if not location:
                    return None
                current = urljoin(current, location)
                continue
            if response.status_code != 200:
                return None
            return await _read_image(response)
    return None


async def fetch_preview_image(url: str, *, referer: str | None = None) -> PreviewImage | None:
    """按镜像顺序下载 url，返回第一张魔数合法的位图；全部失败返回 None。"""
    async with _http_client() as client:
        for candidate in mirror_candidates(url):
            try:
                image = await _fetch_once(client, candidate, referer)
            except (httpx.HTTPError, httpx.InvalidURL) as exc:
                biz.detail(
                    "预览图下载出错，改试下一个镜像。",
                    host=urlsplit(candidate).hostname or "",
                    error=type(exc).__name__,
                    reason=str(exc)[:200],
                )
                continue
            if image is not None:
                remember_good_host(candidate)
                return image
    return None


__all__ = ["PREVIEW_MAX_BYTES", "PreviewImage", "fetch_preview_image", "is_fetchable_image_url", "sniff_image_type"]
