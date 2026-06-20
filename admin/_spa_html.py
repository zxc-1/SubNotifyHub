"""共享：渲染 Vue 3 SPA 入口 HTML.

读取 ``frontend/dist/.vite/manifest.json`` 并把 hashed 文件名注入到
``templates/index.html.j2``。供所有 admin/* 子页路由复用，让 SPA 单文档
接管 view，后端只保留 API + 1 个 HTML 入口。
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import Request
from fastapi.responses import HTMLResponse

from . import routes_base as _routes_base

templates = _routes_base.templates
logger = _routes_base.logger

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_VITE_MANIFEST = _PROJECT_ROOT / "frontend" / "dist" / ".vite" / "manifest.json"
_ASSETS_BASE = "/"  # P8 起 SPA 资源直接挂在根：/assets/<hash>.{js,css}


@lru_cache(maxsize=4)
def _read_manifest(_mtime_ns: int) -> Optional[Dict[str, Any]]:
    """读取并解析 manifest；以 manifest 文件 mtime(纳秒) 作为缓存键。

    mtime 变化（即 ``pnpm build`` 重新生成 manifest）会自然成为新的缓存键 →
    缓存未命中 → 重新读取，因此**构建后无需重启后端**即可热生效。
    """
    try:
        return json.loads(_VITE_MANIFEST.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warn_once(
            "⚠️ Vite manifest 解析失败：将返回'SPA 未构建'提示页。建议：在 frontend/ 目录运行 `pnpm install && pnpm build`（构建后无需重启后端即可生效）。",
            key="admin:spa:manifest_parse_failed",
            路径=str(_VITE_MANIFEST),
            错误=type(exc).__name__,
        )
        return None


def _load_manifest() -> Optional[Dict[str, Any]]:
    """加载 Vite manifest，按文件 mtime 缓存（构建后自动热生效，无需重启后端）。

    每次仅多一次 ``stat()``（开销可忽略）；文件缺失/不可读时按“未构建”处理。
    """
    try:
        mtime_ns = _VITE_MANIFEST.stat().st_mtime_ns
    except OSError:
        return None  # 不存在或不可读 → 视为尚未构建
    return _read_manifest(mtime_ns)


def _resolve_entry() -> tuple[Optional[str], Optional[str]]:
    manifest = _load_manifest()
    if not manifest:
        return (None, None)
    entry = manifest.get("index.html") or manifest.get("src/main.ts")
    if not isinstance(entry, dict):
        return (None, None)
    js = entry.get("file")
    css_list = entry.get("css") or []
    css = css_list[0] if css_list else None
    return (js, css)


def _missing_build_response() -> HTMLResponse:
    msg = (
        "<!doctype html><meta charset='utf-8'>"
        "<title>SPA 未构建</title>"
        "<body style='font-family:system-ui;padding:40px;color:#333'>"
        "<h1>SPA 尚未构建</h1>"
        "<p><code>frontend/dist/.vite/manifest.json</code> 不存在。</p>"
        "<p>在 <code>frontend/</code> 目录运行 <code>pnpm install &amp;&amp; pnpm build</code> 后重试。</p>"
        "</body>"
    )
    return HTMLResponse(msg, status_code=503)


def render_spa_html(request: Request) -> HTMLResponse:
    """渲染 SPA 入口 HTML.

    返回的页面由 Vue Router 接管客户端路由，因此后端无需关心 SPA 内的子路径。
    若 admin 用户已登录会在 ``app_config.user`` 注入用户名，前端可读取。
    若未登录则 ``user`` 为 None，SPA 的路由守卫会跳到 /login。
    """
    main_js, main_css = _resolve_entry()
    if main_js is None:
        return _missing_build_response()

    user_payload = None
    if hasattr(request, "session"):
        admin_user = request.session.get("admin_logged_in") or request.session.get("admin_user") or request.session.get("user")
        if admin_user:
            user_payload = {"name": str(admin_user)}

    csrf = request.session.get("csrf_token") if hasattr(request, "session") else None
    # 初始/默认密码未改时,session 标记 must_change_password;注入 app_config 供前端路由守卫强制改密。
    must_change_password = _routes_base.session_bool(request.session.get("must_change_password", False)) if hasattr(request, "session") else False

    app_info = _routes_base.get_app_info(request)

    return templates.TemplateResponse(
        request,
        "index.html.j2",
        {
            "request": request,
            "main_js": main_js,
            "main_css": main_css,
            "assets_base": _ASSETS_BASE,
            "app_config": {
                "csrf": csrf,
                "user": user_payload,
                "must_change_password": must_change_password,
                "app_name": app_info.get("app_name", "SubNotifyHub"),
                "app_version": app_info.get("app_version", ""),
            },
        },
    )


__all__ = ["render_spa_html"]
