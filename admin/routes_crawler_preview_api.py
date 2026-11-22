"""Admin routes: NSFW 预览图代理子路由（从 routes_crawler_api 拆出，主文件已贴着模块化行数红线）。

前缀、鉴权与主文件一致。usecase 仍经主文件的 ``_uc`` 取得，测试对 ``routes_crawler_api._uc`` 的
monkeypatch 照样拦得住本路由；主文件反过来要用本模块的 ``preview_proxy_urls``，所以这里在调用点
导入主文件，避免模块级循环导入。
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response

from crawler.preview_images import is_fetchable_image_url

from .routes_base import get_admin_user

router = APIRouter(prefix="/admin/crawler/api", tags=["crawler"])


def preview_proxy_urls(item_id: int, urls: Any) -> list[str]:
    """预览图改走同源代理（服务端带 referer、按镜像重试），原图地址放在 u 参数里；不可抓取的地址直接丢掉。"""
    return [
        f"/admin/crawler/api/posters/{item_id}/preview?{urlencode({'u': url})}"
        for url in (str(item or "").strip() for item in (urls or []))
        if is_fetchable_image_url(url)
    ]


@router.get("/posters/{item_id}/preview")
async def poster_preview(
    request: Request,
    item_id: int,
    u: str = Query(..., max_length=2048),
    _user: str = Depends(get_admin_user),
) -> Response:
    """代理帖子预览图：只放行属于该帖的图（404），上游和镜像都失败时 502 且不缓存。"""
    from . import routes_crawler_api as crawler_api

    result = await crawler_api._uc(request).preview(item_id=item_id, url=u)
    if not result.allowed:
        return Response(status_code=404)
    if result.image is None:
        return Response(status_code=502, headers={"Cache-Control": "no-store"})
    return Response(
        content=result.image.data,
        media_type=result.image.mime,
        headers={"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"},
    )
