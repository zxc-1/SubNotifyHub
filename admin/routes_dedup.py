"""Admin routes: Dedup page (thin)."""

from __future__ import annotations

from . import routes_base as _routes_base
from ._spa_html import render_spa_html

router = _routes_base.APIRouter(tags=["dedup"])

Request = _routes_base.Request
Depends = _routes_base.Depends

get_admin_user = _routes_base.get_admin_user


async def _admin_dedup_spa_page(request: Request, _user: str = Depends(get_admin_user)):
    """Dedup 入口 — Vue Router 接管，渲染 DuplicatesPage / MonitorPage / SettingsPage."""
    return render_spa_html(request)


for _path in ("/admin/dedup", "/admin/dedup/monitor", "/admin/dedup/settings"):
    router.add_api_route(_path, _admin_dedup_spa_page, methods=["GET"])


__all__ = ["router"]
