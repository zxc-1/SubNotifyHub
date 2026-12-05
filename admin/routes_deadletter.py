"""Admin routes: 通知死信（services/deadletter/usecases.py）。

- GET  /admin/api/deadletters?include_handled=0|1 ：最新的在前，最多 200 条；pending 是还没处理的条数
- POST /admin/api/deadletters/{id}/replay        ：补发（合并通知直接发；单条放回通知队列）
- POST /admin/api/deadletters/{id}/dismiss       ：标记已处理，不补发；已经处理过的保持原样
记录不存在或文件已变时 404（DEADLETTER_NOT_FOUND）；没补发成功时 409，记录保持待处理，错误码区分：
DEADLETTER_REPLAY_FAILED（队列没跑、队列满、演练模式、渠道拒绝）、DEADLETTER_RESEND_UNKNOWN（补发又超时，可能已送到）、
DEADLETTER_ALREADY_HANDLED（别处已经处理）、DEADLETTER_REPLAY_BUSY（同一条正在补发）。
"""

from __future__ import annotations

import asyncio
from typing import Any, Dict

from api.responses import error_response
from services.deadletter import usecases as deadletter

from . import routes_base as _routes_base

router = _routes_base.APIRouter()
Request = _routes_base.Request
JSONResponse = _routes_base.JSONResponse
Depends = _routes_base.Depends
get_admin_user = _routes_base.get_admin_user

_NOT_FOUND = "找不到这条死信，可能已被清理"


def _not_found() -> JSONResponse:
    return error_response(deadletter.CODE_NOT_FOUND, _NOT_FOUND, status_code=404)


@router.get("/admin/api/deadletters", response_class=JSONResponse)
async def admin_deadletters(user: str = Depends(get_admin_user), include_handled: bool = False) -> Dict[str, Any]:
    return await asyncio.to_thread(deadletter.list_deadletters, include_handled=include_handled)


@router.post("/admin/api/deadletters/{record_id}/replay", response_class=JSONResponse, response_model=None)
async def admin_deadletter_replay(request: Request, record_id: str, user: str = Depends(get_admin_user)) -> Dict[str, Any] | JSONResponse:
    try:
        return await deadletter.replay_deadletter(request.app, record_id, user=user)
    except deadletter.DeadletterNotFoundError:
        return _not_found()
    except deadletter.DeadletterReplayError as exc:
        return error_response(exc.code, str(exc), status_code=409)


@router.post("/admin/api/deadletters/{record_id}/dismiss", response_class=JSONResponse, response_model=None)
async def admin_deadletter_dismiss(record_id: str, user: str = Depends(get_admin_user)) -> Dict[str, Any] | JSONResponse:
    try:
        await asyncio.to_thread(deadletter.dismiss_deadletter, record_id, user=user)
    except deadletter.DeadletterNotFoundError:
        return _not_found()
    return {"ok": True}


__all__ = ["router"]
