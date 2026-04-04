from __future__ import annotations

from typing import Dict, Optional, Tuple

import httpx

from core.logging import get_biz_logger

from .poster_cache_keys import guess_image_ext

biz = get_biz_logger(__name__)


logger = biz  # backward-compatible alias


async def download_image_bytes(
    *,
    client: httpx.AsyncClient,
    url: str,
    headers: Dict[str, str],
    allowed_mimes: set[str],
    max_bytes: int,
    chunk_size: int,
    timeout: httpx.Timeout,
) -> Optional[Tuple[bytes, str, str, int]]:
    """Stream-download an image with caps and MIME validation.

    Returns (content_bytes, ext, content_type, total_bytes) or None on failure.
    """

    try:
        async with client.stream(
            "GET",
            url,
            headers=headers,
            follow_redirects=True,
            timeout=timeout,
        ) as resp:
            if resp.status_code >= 400:
                biz.warn(
                    f"海报下载失败：HTTP 状态码 {resp.status_code}。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                    status=resp.status_code,
                    地址=url,
                )
                return None

            ct = (resp.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
            if not ct or ct not in allowed_mimes:
                biz.warn(
                    f"海报下载失败：不支持的 MIME 类型 {ct or '(空)'}。建议：请检查图片源是否返回 image/* 类型，必要时更换图源或关闭该来源。",
                    mime=ct or "",
                    地址=url,
                )
                return None

            # content-length upper bound
            cl = None
            try:
                cl = resp.headers.get("content-length")
                if cl:
                    n = int(cl)
                    if n > max_bytes:
                        biz.warn(
                            f"海报下载失败：文件过大 {n} 字节（限制 {max_bytes} 字节）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                            size=n,
                            max_bytes=max_bytes,
                            url=url,
                        )
                        return None
            except (ValueError, TypeError) as e:
                biz.warn_once(
                    f"⚠️ 非关键异常已忽略：Content-Length 解析失败（已忽略）：值={cl!r}, 原因={type(e).__name__}。"
                    "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                )

            ext = guess_image_ext(url, ct)

            total = 0
            buf = bytearray()
            async for chunk in resp.aiter_bytes(chunk_size=chunk_size):
                if not chunk:
                    continue
                total += len(chunk)
                if total > max_bytes:
                    biz.warn(
                        f"海报下载失败：流式传输超过大小限制 {total} 字节（限制 {max_bytes} 字节）。"
                        "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                        size=total,
                        max_bytes=max_bytes,
                        url=url,
                    )
                    return None
                buf.extend(chunk)

            if total <= 0:
                biz.warn("海报下载失败：响应内容为空。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", 地址=url)
                return None

            return bytes(buf), ext, ct, total

    except Exception as e:
        biz.warn_once("海报下载异常。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
        return None
