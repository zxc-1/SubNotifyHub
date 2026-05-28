"""Admin pages router: SPA HTML 入口 + login/logout/password + favicon + 旧路径兼容跳转。"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import Depends, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse

from services.pages.usecases import PagesUsecase

from . import routes_base as _routes_base
from ._spa_html import render_spa_html

router = _routes_base.APIRouter()

get_admin_user = _routes_base.get_admin_user
log_fetch = _routes_base.log_fetch
log_run = _routes_base.log_run
logger = _routes_base.logger

# Keep PagesUsecase around for ``admin_recent_json`` (consumed by
# routes_dashboard_api.py). The SPA handlers below don't use it directly.
_pages_uc = PagesUsecase()


def _redirect_login() -> RedirectResponse:
    return RedirectResponse(url="/admin/login", status_code=status.HTTP_302_FOUND)


def _home_handler(label: str):
    async def _h(request: Request):
        log_fetch(logger, f"📄 打开页面：{label}（SPA）")
        if not request.session.get("admin_logged_in"):
            return _redirect_login()
        return render_spa_html(request)

    return _h


def _authed_handler(label: str):
    async def _h(request: Request, _user: str = Depends(get_admin_user)):
        log_fetch(logger, f"📄 打开页面：{label}（SPA）")
        return render_spa_html(request)

    return _h


async def _login_page(request: Request):
    log_fetch(logger, "📄 打开页面：管理员登录页（SPA）")
    if request.session.get("admin_logged_in"):
        return RedirectResponse(url="/admin", status_code=status.HTTP_302_FOUND)
    return render_spa_html(request)


async def _logout_page(request: Request):
    log_run(logger, "▶️ 管理后台：退出登录")
    try:
        request.session.clear()
    except Exception:
        for _k in ("admin_logged_in", "must_change_password"):
            request.session.pop(_k, None)
    return _redirect_login()


async def _favicon():
    return RedirectResponse(url="/static/img/icon.png", status_code=status.HTTP_302_FOUND)


# SPA 入口（需要登录态；未登录跳 /admin/login）
for _p, _lbl in (
    ("/admin", "后台首页"),
    ("/", "后台首页"),
    ("/admin/dashboard-home", "仪表盘首页"),
):
    router.add_api_route(_p, _home_handler(_lbl), methods=["GET"])

# SPA 入口（强制依赖 admin user，避免无 session 访问）
for _p, _lbl in (
    ("/admin/password", "修改密码页"),
    ("/admin/config", "统一配置页"),
):
    router.add_api_route(_p, _authed_handler(_lbl), methods=["GET"])

# login / logout / favicon
for _p, _f in (
    ("/admin/login", _login_page),
    ("/admin/logout", _logout_page),
    ("/favicon.ico", _favicon),
):
    router.add_api_route(_p, _f, methods=["GET"])


# ---------------------------------------------------------------------------
# 兼容跳转：旧 URL → 统一配置页对应锚点。保留以避免外链/书签 404。
# ---------------------------------------------------------------------------


@router.get("/admin/settings")
async def admin_settings_page(request: Request, user: str = Depends(get_admin_user)):
    log_fetch(logger, "↪️ 设置页已迁移：跳转到统一配置页（#settings）")
    return RedirectResponse(url="/admin/config#settings", status_code=status.HTTP_302_FOUND)


@router.get("/admin/forward")
async def admin_forward_page(request: Request, user: str = Depends(get_admin_user)):
    log_fetch(logger, "↪️ Forward 页已迁移：跳转到统一配置页（#forward）")
    return RedirectResponse(url="/admin/config#forward", status_code=status.HTTP_302_FOUND)


@router.get("/admin/bot")
async def admin_bot_page(request: Request, user: str = Depends(get_admin_user)):
    log_fetch(logger, "↪️ Bot 配置页已迁移：跳转到统一配置页（#telegram）")
    return RedirectResponse(url="/admin/config#telegram", status_code=status.HTTP_302_FOUND)


@router.get("/admin/tgbot")
async def admin_tgbot_page(request: Request, user: str = Depends(get_admin_user)):
    log_fetch(logger, "↪️ TG Bot 页已迁移：跳转到统一配置页（#telegram）")
    return RedirectResponse(url="/admin/config#telegram", status_code=status.HTTP_302_FOUND)


# ---------------------------------------------------------------------------
# admin_recent_json: 内部数据函数（被 routes_dashboard_api 直接 import 调用，
# 不挂到 router 上）。保留以避免破坏 /admin/api/dashboard/recent。
# ---------------------------------------------------------------------------


async def admin_recent_json(
    request: Request,
    limit: int = 10,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Recent items for dashboard polling.

    Prefer Emby recent items (with posters) when configured; fallback to recent_store.
    """
    return await _pages_uc.get_recent_json(request=request, limit=limit)


# ---------------------------------------------------------------------------
# 调试页（test1-8）—— 仅 admin 可见，保留用于本地排查；不属于 SPA。PR-3 时
# 一并清理。
# ---------------------------------------------------------------------------


@router.get("/admin/test")
async def admin_test_page(user: str = Depends(get_admin_user)):
    from core.static_assets import static_url

    css_base = static_url("css/base.css")
    return HTMLResponse(f"""<!DOCTYPE html>
<html><head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<link rel="stylesheet" href="{css_base}">
</head><body>
<h1 style="color:white;padding:20px;">TEST OK</h1>
<p style="color:#ccc;padding:20px;">If you see this, the page loaded.</p>
</body></html>""")


@router.get("/admin/test2")
async def admin_test_page2(user: str = Depends(get_admin_user)):
    from core.static_assets import static_url

    css_base = static_url("css/base.css")
    css_dash = static_url("css/dashboard.css")
    css_theme = static_url("css/theme-light.css")
    css_anim = static_url("css/animations.css")
    css_resp = static_url("css/responsive.css")
    css_hotlist = static_url("css/hotlist.css")
    css_settings = static_url("css/settings.css")

    js_common = static_url("js/common.js")
    js_dash = static_url("js/dashboard.js")

    return HTMLResponse(f"""<!DOCTYPE html>
<html><head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<link rel="stylesheet" href="{css_base}">
<link rel="stylesheet" href="{css_dash}">
<link rel="stylesheet" href="{css_theme}">
<link rel="stylesheet" href="{css_anim}">
<link rel="stylesheet" href="{css_resp}">
<link rel="stylesheet" href="{css_hotlist}">
<link rel="stylesheet" href="{css_settings}">
</head><body>
<h1 style="color:white;padding:20px;">TEST2 - All CSS loaded</h1>
<script src="{js_common}"></script>
<script src="{js_dash}"></script>
</body></html>""")


@router.get("/admin/test3")
async def admin_test_page3(user: str = Depends(get_admin_user)):
    import pathlib

    html = pathlib.Path("/tmp/half1.html").read_text()
    return HTMLResponse(html)


@router.get("/admin/test4")
async def admin_test_page4(user: str = Depends(get_admin_user)):
    import pathlib

    p = pathlib.Path("/app/static/test_full.html")
    if not p.exists():
        return HTMLResponse("file not found", status_code=404)
    return HTMLResponse(p.read_text(encoding="utf-8"))


@router.get("/admin/test5")
async def admin_test_page5(user: str = Depends(get_admin_user)):
    import asyncio
    import pathlib

    await asyncio.sleep(1.5)  # 模拟旧 _build_dashboard_context 的延迟
    p = pathlib.Path("/app/static/test_full.html")
    if not p.exists():
        return HTMLResponse("file not found", status_code=404)
    return HTMLResponse(p.read_text(encoding="utf-8"))


@router.get("/admin/test6")
async def admin_test_page6(user: str = Depends(get_admin_user)):
    import asyncio
    import pathlib

    await asyncio.sleep(0.5)
    p = pathlib.Path("/app/static/test_full.html")
    if not p.exists():
        return HTMLResponse("file not found", status_code=404)
    return HTMLResponse(p.read_text(encoding="utf-8"))


@router.get("/admin/test7")
async def admin_test_page7(user: str = Depends(get_admin_user)):
    import asyncio
    import pathlib

    await asyncio.sleep(0.1)
    p = pathlib.Path("/app/static/test_full.html")
    if not p.exists():
        return HTMLResponse("file not found", status_code=404)
    return HTMLResponse(p.read_text(encoding="utf-8"))


@router.get("/admin/test8")
async def admin_test_page8(user: str = Depends(get_admin_user)):
    import pathlib

    p = pathlib.Path("/app/static/test_full.html")
    return HTMLResponse(p.read_text(encoding="utf-8"))
