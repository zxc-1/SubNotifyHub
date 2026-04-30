"""Admin routes: UI preferences API (thin)."""

from __future__ import annotations

from services.ui_prefs import get_ui_prefs_usecase

from . import routes_base as _routes_base

router = _routes_base.APIRouter()

HTTPException = _routes_base.HTTPException
Request = _routes_base.Request
JSONResponse = _routes_base.JSONResponse

logger = _routes_base.logger
log_fetch = _routes_base.log_fetch
log_run = _routes_base.log_run
log_ok = _routes_base.log_ok
get_admin_user = _routes_base.get_admin_user


@router.get("/api/ui_prefs", response_class=JSONResponse)
async def api_get_ui_prefs(request: Request):
    get_admin_user(request)
    log_fetch(logger, "📥 UI 偏好：读取")
    uc = get_ui_prefs_usecase()
    prefs = await uc.get_prefs()
    return {"ok": True, "prefs": prefs}


@router.post("/api/ui_prefs", response_class=JSONResponse)
async def api_save_ui_prefs(request: Request):
    get_admin_user(request)
    log_run(logger, "▶️ UI 偏好：保存")
    try:
        body = await request.json()
    except (ValueError, TypeError) as e:
        logger.warn_once(
            "UI 偏好：解析 JSON 请求体失败，已使用空配置 {}（已忽略）。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e
        )
        body = {}
    uc = get_ui_prefs_usecase()
    try:
        await uc.save_prefs(body)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except RuntimeError as e:
        raise HTTPException(status_code=500, detail=str(e)) from e
    log_ok(logger, "✅ UI 偏好：已保存")
    return {"ok": True}


__all__ = ["router"]
