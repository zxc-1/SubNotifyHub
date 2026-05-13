"""Admin routes: pages (admin home + recent)."""

from __future__ import annotations

import json
from typing import Any, Dict
from urllib.parse import urlparse

from fastapi import status
from fastapi.responses import HTMLResponse

from services.pages.usecases import PagesUsecase

from . import routes_base as _routes_base

# --- explicit re-exports from .routes_base (replacing star import) ---
ADMIN_BOOL_KEYS = _routes_base.ADMIN_BOOL_KEYS
ADMIN_LIST_KEYS = _routes_base.ADMIN_LIST_KEYS
ADMIN_TEXT_KEYS = _routes_base.ADMIN_TEXT_KEYS
Depends = _routes_base.Depends
ENV_PATH = _routes_base.ENV_PATH


def _split_scheme_host(url: str) -> tuple[str, str]:
    url = (url or "").strip()
    if not url:
        return ("http", "")
    if "://" not in url:
        # treat as host[:port][/path]
        return ("http", url)
    p = urlparse(url)
    scheme = (p.scheme or "http").lower()
    host = p.netloc
    # keep optional path for reverse proxies
    if p.path and p.path != "/":
        host = host + p.path
    return (scheme, host)


FORWARD_BOOL_KEYS = _routes_base.FORWARD_BOOL_KEYS
HTTPException = _routes_base.HTTPException
JSONResponse = _routes_base.JSONResponse
RedirectResponse = _routes_base.RedirectResponse
Request = _routes_base.Request
UI_PREFS_PATH = _routes_base.UI_PREFS_PATH
_apply_runtime_settings = _routes_base._apply_runtime_settings
_is_ui_inline_hint_text = _routes_base._is_ui_inline_hint_text
_mask_secret = _routes_base._mask_secret
dump_env_file = _routes_base.dump_env_file
generate_random_password = _routes_base.generate_random_password
get_admin_user = _routes_base.get_admin_user
get_settings = _routes_base.get_settings
get_app_info = _routes_base.get_app_info
hash_password = _routes_base.hash_password
is_legacy_hash = _routes_base.is_legacy_hash
load_admin_credentials = _routes_base.load_admin_credentials
load_admin_record = _routes_base.load_admin_record
load_env_file = _routes_base.load_env_file
load_json = _routes_base.load_json
log_fetch = _routes_base.log_fetch
log_ok = _routes_base.log_ok
log_run = _routes_base.log_run
logger = _routes_base.logger

_pages_uc = PagesUsecase()
reload_settings = _routes_base.reload_settings
# Standalone router for this module (included by admin.routes)
router = _routes_base.APIRouter()
save_admin_credentials = _routes_base.save_admin_credentials
save_json = _routes_base.save_json
templates = _routes_base.templates
verify_password = _routes_base.verify_password


@router.get("/admin/login")
async def admin_login_page(request: Request):
    """Render admin login page."""
    log_fetch(logger, "📄 打开页面：管理员登录页")
    flash = request.session.pop("flash", None)
    # If already logged in, go home.
    if request.session.get("admin_logged_in"):
        return RedirectResponse(url="/admin", status_code=status.HTTP_302_FOUND)
    return templates.TemplateResponse(
        request,
        "login.html",
        {
            "request": request,
            "flash_json": flash,
            "default_username": getattr(get_settings(), "ADMIN_USERNAME", "admin") or "admin",
            **get_app_info(request),
        },
    )


@router.get("/admin/logout")
async def admin_logout_page(request: Request):
    """Logout and redirect to login."""
    log_run(logger, "▶️ 管理后台：退出登录")
    try:
        request.session.clear()
    except Exception:
        # best-effort
        request.session.pop("admin_logged_in", None)
        request.session.pop("must_change_password", None)
    return RedirectResponse(url="/admin/login", status_code=status.HTTP_302_FOUND)


@router.get("/favicon.ico")
async def favicon_redirect():
    return RedirectResponse(url="/static/img/icon.png", status_code=status.HTTP_302_FOUND)


@router.get("/admin/password")
async def admin_password_page(request: Request, user: str = Depends(get_admin_user)):
    """Render change password page."""
    log_fetch(logger, "📄 打开页面：修改密码页")
    flash = request.session.pop("flash", None)
    flash_json = json.dumps(flash, ensure_ascii=False) if flash else ""
    must_change_password = bool(request.session.get("must_change_password", False))
    return templates.TemplateResponse(
        request,
        "password.html",
        {
            "request": request,
            "user": user,
            "must_change_password": must_change_password,
            "flash_json": flash_json,
            **get_app_info(request),
        },
    )


async def _build_dashboard_context(request: Request) -> Dict[str, Any]:
    """Build shared SSR context for dashboard shell and home iframe."""
    ctx = await _pages_uc.build_admin_page_context(request=request)
    return {
        "request": request,
        "is_authed": True,
        # Keep compatibility: some templates reference `settings`.
        "settings": get_settings(),
        # Default hotlist preview (the page loads via API later).
        "hotlists": [],
        **get_app_info(request),
        **ctx,
    }


@router.get("/admin")
@router.get("/")
async def admin_page(request: Request):
    log_fetch(logger, "📄 打开页面：仪表盘/后台首页")

    is_authed = bool(request.session.get("admin_logged_in"))
    if not is_authed:
        return RedirectResponse(url="/admin/login", status_code=status.HTTP_302_FOUND)
    get_admin_user(request)

    flash = request.session.pop("flash", None)
    flash_json = json.dumps(flash, ensure_ascii=False) if flash else ""

    # Admin landing page uses the main dashboard template.
    # (There is no templates/pages/admin.html in this repo.)
    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "flash_json": flash_json,
            **await _build_dashboard_context(request),
        },
    )


@router.get("/admin/dashboard-home")
async def admin_dashboard_home_page(request: Request):
    log_fetch(logger, "📄 打开页面：仪表盘首页子页")

    is_authed = bool(request.session.get("admin_logged_in"))
    if not is_authed:
        return RedirectResponse(url="/admin/login", status_code=status.HTTP_302_FOUND)
    get_admin_user(request)

    return templates.TemplateResponse(
        request,
        "pages/admin_dashboard.html",
        {
            "active_nav": "home",
            **await _build_dashboard_context(request),
        },
    )


async def admin_recent_json(
    request: Request,
    limit: int = 10,
    user: str = Depends(get_admin_user),
) -> Dict[str, Any]:
    """Recent items for dashboard polling.

    Prefer Emby recent items (with posters) when configured; fallback to recent_store.
    """
    return await _pages_uc.get_recent_json(request=request, limit=limit)


@router.get("/admin/settings")
async def admin_settings_page(request: Request, user: str = Depends(get_admin_user)):
    """Legacy Settings page (migrated).

    We intentionally consolidate admin configuration into /admin/config.
    Keeping this route as a redirect avoids maintaining multiple drifting pages.
    """
    log_fetch(logger, "↪️ 设置页已迁移：跳转到统一配置页（#settings）")
    return RedirectResponse(url="/admin/config#settings", status_code=status.HTTP_302_FOUND)


@router.get("/admin/forward")
async def admin_forward_page(request: Request, user: str = Depends(get_admin_user)):
    """Legacy Forward page (migrated)."""
    log_fetch(logger, "↪️ Forward 页已迁移：跳转到统一配置页（#forward）")
    return RedirectResponse(url="/admin/config#forward", status_code=status.HTTP_302_FOUND)


@router.get("/admin/bot")
async def admin_bot_page(request: Request, user: str = Depends(get_admin_user)):
    """Legacy Bot page (migrated)."""
    log_fetch(logger, "↪️ Bot 配置页已迁移：跳转到统一配置页（#telegram）")
    return RedirectResponse(url="/admin/config#telegram", status_code=status.HTTP_302_FOUND)


@router.get("/admin/tgbot")
async def admin_tgbot_page(request: Request, user: str = Depends(get_admin_user)):
    """Legacy TG Bot page (migrated)."""
    log_fetch(logger, "↪️ TG Bot 页已迁移：跳转到统一配置页（#telegram）")
    return RedirectResponse(url="/admin/config#telegram", status_code=status.HTTP_302_FOUND)


@router.get("/admin/config")
async def admin_config_page(request: Request, user: str = Depends(get_admin_user)):
    """统一配置页面 - 合并 Settings/TG Bot/Forward 配置"""
    log_fetch(logger, "📄 打开页面：统一配置页")

    cur_settings = get_settings()
    flash = request.session.pop("flash", None)
    flash_json = json.dumps(flash, ensure_ascii=False) if flash else ""

    return templates.TemplateResponse(
        request,
        "pages/admin_config.html",
        {
            "request": request,
            "settings": cur_settings,
            "active_nav": "config",
            "flash_json": flash_json,
            "is_authed": True,
            **get_app_info(request),
        },
    )


@router.get("/admin/test")
async def admin_test_page(user: str = Depends(get_admin_user)):
    # 调试页也统一走 static_url，保持与后台页面相同的源码直出路径规则。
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

    await asyncio.sleep(1.5)  # 模拟 build_dashboard_context 的延迟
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
