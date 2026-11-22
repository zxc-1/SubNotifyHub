"""Admin routes: 任务页「正在抓取」轻量轮询（从 routes_crawler_api 拆出，保持主文件在模块化行数红线内）。

/task-dash 每次都重算 41 万行文章的入库 / 节律 / 库存 / 抓取量，冷查询约 2 秒；有任务在跑时前端
每几秒要的只是正在跑的 run 和排队个数，所以单独一个只查 crawler_runs 的端点。
沿用主文件的 ``_uc`` / ``_unwrap_uc`` / ``ok_envelope``（经模块对象引用，测试打桩仍生效）。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request

from . import routes_crawler_api as crawler_api
from .routes_base import get_admin_user

router = APIRouter(prefix="/admin/crawler/api", tags=["crawler"])


@router.get("/task-dash/live")
async def task_dash_live(request: Request, _user: str = Depends(get_admin_user)) -> dict[str, Any]:
    ok, data, error = crawler_api._unwrap_uc(await crawler_api._uc(request).task_live())
    if not ok:
        return {"success": False, "data": None, "error": error}
    payload = dict(data or {})
    return crawler_api.ok_envelope({"live_run": payload.get("live_run"), "queued": int(payload.get("queued") or 0)})
