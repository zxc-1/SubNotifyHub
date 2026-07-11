"""Admin routes: NSFW 数据导入子路由（从 routes_crawler_api 拆出）。

导入相关端点（preview / apply / jobs 轮询 / active）自成一组，从主 BFF 文件抽出以
保持主文件在模块化行数红线内。前缀、鉴权、envelope 约定与主文件完全一致。

复用主文件的 ``_uc`` / ``_unwrap_uc`` / ``ok_envelope`` 单一事实源：通过模块对象在调用点
引用（``crawler_api._uc(...)``），而非 ``from ... import _uc`` 绑定名，这样测试对
``routes_crawler_api._uc`` 的 monkeypatch 仍能拦截本子路由，避免拆分后打桩失效。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, File, Request, UploadFile

from . import routes_crawler_api as crawler_api
from .routes_base import get_admin_user

router = APIRouter(prefix="/admin/crawler/api", tags=["crawler"])

_IMPORT_APPLY_BODY = Body(default_factory=dict)
_IMPORT_PREVIEW_FILE = File(...)


@router.post("/import/preview")
async def import_preview(
    request: Request,
    file: UploadFile = _IMPORT_PREVIEW_FILE,
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    resp = await crawler_api._uc(request).import_preview(file)
    ok, data, error = crawler_api._unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}
    return crawler_api.ok_envelope(data or {})


@router.post("/import/apply")
async def import_apply(
    request: Request,
    body: dict[str, Any] = _IMPORT_APPLY_BODY,
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    resp = await crawler_api._uc(request).import_apply(import_id=str(body.get("import_id") or ""), confirm=bool(body.get("confirm") is True))
    ok, data, error = crawler_api._unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}
    return crawler_api.ok_envelope(data or {})


# 注意：/import/jobs/active 必须在 /import/jobs/{job_id} 之前注册，
# 否则 "active" 会被当成 job_id 命中动态路由。
@router.get("/import/jobs/active")
async def import_active_job(
    request: Request,
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    resp = await crawler_api._uc(request).import_active_job()
    ok, data, error = crawler_api._unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}
    return crawler_api.ok_envelope(data or {})


@router.get("/import/jobs/{job_id}")
async def import_job_status(
    request: Request,
    job_id: str,
    _user: str = Depends(get_admin_user),
) -> dict[str, Any]:
    resp = await crawler_api._uc(request).import_job_status(job_id=job_id)
    ok, data, error = crawler_api._unwrap_uc(resp)
    if not ok:
        return {"success": False, "data": None, "error": error}
    return crawler_api.ok_envelope(data or {})
