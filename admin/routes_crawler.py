from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from ._spa_html import render_spa_html
from .routes_base import get_admin_user

router = APIRouter(prefix="/admin/crawler", tags=["crawler"])


@router.get("", response_class=HTMLResponse)
async def admin_crawler_page(request: Request, user: str = Depends(get_admin_user)):
    """海报墙入口 — Vue Router 接管渲染 WallPage / TasksPage."""
    return render_spa_html(request)


@router.get("/tasks", response_class=HTMLResponse)
async def admin_crawler_tasks_page(request: Request, user: str = Depends(get_admin_user)):
    """任务页入口 — Vue Router 接管渲染 TasksPage."""
    return render_spa_html(request)
