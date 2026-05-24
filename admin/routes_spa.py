"""Admin routes: SPA fallback (P1–P7 双系统并行运行).

In P1–P7 the new Vue 3 SPA is served under ``/spa-next/*`` to let it ship
alongside the legacy admin pages. P8 will lift this prefix and remove the
legacy templates entirely.

Layout:

- ``/spa-next/assets/*`` → static files baked by ``vite build`` into
  ``frontend/dist/assets/`` (mounted in bootstrap_app_factory).
- All other ``/spa-next/*`` paths render ``templates/index.html.j2`` with the
  current Vite manifest, letting Vue Router take over client-side routing.

If ``frontend/dist`` is absent (developer hasn't run ``pnpm build``), a
descriptive HTML hint is returned instead of crashing the server.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import Depends, Request
from fastapi.responses import HTMLResponse

from . import routes_base as _routes_base

router = _routes_base.APIRouter()
templates = _routes_base.templates
logger = _routes_base.logger
get_admin_user = _routes_base.get_admin_user

# Repository root: admin/ is at top level, so .parent is the project root.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_VITE_MANIFEST = _PROJECT_ROOT / "frontend" / "dist" / ".vite" / "manifest.json"

# Vite is built with ``base: '/spa-next/'`` so emitted asset URLs already
# embed that prefix; the assets themselves are served by a StaticFiles mount
# at /spa-next/assets in bootstrap_app_factory.
_SPA_PREFIX = "/spa-next"


@lru_cache(maxsize=1)
def _load_manifest() -> Optional[Dict[str, Any]]:
    """Read Vite manifest.json once; returns None if missing."""
    if not _VITE_MANIFEST.exists():
        return None
    try:
        return json.loads(_VITE_MANIFEST.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        logger.warn("⚠️ Vite manifest 解析失败：将返回 SPA 未构建提示页。建议：检查 manifest 文件内容或重新运行前端构建。", manifest=str(_VITE_MANIFEST))
        return None


def _resolve_entry() -> tuple[Optional[str], Optional[str]]:
    """Return ``(main_js, main_css)`` extracted from manifest, or (None, None).

    Vite manifest paths look like ``assets/index-<hash>.js``. They are
    served verbatim because the StaticFiles mount at ``/spa-next`` exposes
    ``frontend/dist/`` as its root.
    """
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
        "<p>在 <code>frontend/</code> 目录运行 <code>pnpm install &amp;&amp; pnpm build</code> 后重试。"
        "开发态可直接访问 <code>http://localhost:5173</code>（Vite dev server）。</p>"
        "</body>"
    )
    return HTMLResponse(msg, status_code=503)


@router.get(_SPA_PREFIX, include_in_schema=False)
@router.get(_SPA_PREFIX + "/", include_in_schema=False)
@router.get(_SPA_PREFIX + "/{full_path:path}", include_in_schema=False)
async def spa_fallback(request: Request, full_path: str = "", _user: str = Depends(get_admin_user)) -> HTMLResponse:
    """Serve the SPA entry HTML for any /spa-next/* path."""
    main_js, main_css = _resolve_entry()
    if main_js is None:
        return _missing_build_response()

    csrf = request.session.get("csrf_token") if hasattr(request, "session") else None
    user_payload = None
    if hasattr(request, "session"):
        admin_user = request.session.get("admin_user") or request.session.get("user")
        if admin_user:
            user_payload = {"name": str(admin_user)}

    return templates.TemplateResponse(
        request,
        "index.html.j2",
        {
            "request": request,
            "main_js": main_js,
            "main_css": main_css,
            "assets_base": "/spa-next/",
            "app_config": {
                "csrf": csrf,
                "user": user_payload,
            },
        },
    )


__all__ = ["router"]
