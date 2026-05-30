"""Admin routes: Dedup page (thin)."""

from __future__ import annotations

from . import routes_base as _routes_base
from ._spa_html import render_spa_html

router = _routes_base.APIRouter(tags=["dedup"])

Request = _routes_base.Request
Depends = _routes_base.Depends

get_admin_user = _routes_base.get_admin_user


@router.get("/admin/dedup")
async def admin_dedup_page(request: Request, _user: str = Depends(get_admin_user)):
    """Dedup 入口 — Vue Router 接管，渲染 DuplicatesPage / MonitorPage / SettingsPage."""
    return render_spa_html(request)


__all__ = ["router"]
