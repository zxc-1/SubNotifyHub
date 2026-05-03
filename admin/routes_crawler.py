from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from .routes_base import get_admin_user

router = APIRouter(prefix="/admin/crawler", tags=["crawler"])


@router.get("", response_class=HTMLResponse)
async def admin_crawler_page(request: Request, user: str = Depends(get_admin_user)):
    """NSFW 管理页面。"""
    from .routes_base import get_app_info, get_settings, templates

    return templates.TemplateResponse(
        request,
        "pages/admin_crawler.html",
        {
            "request": request,
            "settings": get_settings(),
            "active_nav": "crawler",
            "is_authed": True,
            **get_app_info(request),
        },
    )
