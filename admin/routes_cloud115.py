"""Admin routes: Cloud115 QR/login helpers & APIs (thin routes)."""

from __future__ import annotations

from typing import Any, Dict

from services.cloud115 import usecases as cloud115_uc

from . import routes_base as _routes_base

Depends = _routes_base.Depends
JSONResponse = _routes_base.JSONResponse
Request = _routes_base.Request
get_admin_user = _routes_base.get_admin_user

router = _routes_base.APIRouter()


async def admin_test_cloud115(user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    return await cloud115_uc.test_cookie()


@router.post("/admin/api/config/cloud115/qrcode/start", response_class=JSONResponse)
async def admin_cloud115_qrcode_start(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    try:
        payload = await request.json()
    except ValueError as exc:
        raise _routes_base.HTTPException(status_code=400, detail="INVALID_JSON") from exc
    if not isinstance(payload, dict):
        raise _routes_base.HTTPException(status_code=400, detail="JSON_OBJECT_REQUIRED")
    return await cloud115_uc.qrcode_start(payload)


@router.get("/admin/api/config/cloud115/qrcode/poll", response_class=JSONResponse)
async def admin_cloud115_qrcode_poll(qid: str = "", qtoken: str = "", user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    return await cloud115_uc.qrcode_poll(qid=qid, qtoken=qtoken)


@router.get("/admin/api/config/cloud115/downpath", response_class=JSONResponse)
async def admin_cloud115_downpath(user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    return await cloud115_uc.list_downpath()


@router.post("/admin/api/config/cloud115/sync-from-mediahelp", response_class=JSONResponse)
async def admin_cloud115_sync_from_mediahelp(user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    return await cloud115_uc.sync_cookie_from_mediahelp()


__all__ = ["router"]
