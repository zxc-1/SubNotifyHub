from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


async def list_runs(
    *,
    request: Any,
    plan_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
    get_pool: Any,
    resp_ok: Any,
) -> dict[str, Any]:
    from crawler.runs.store import list_runs as _list_runs

    with biz.entry(domain="NSFW", action="执行记录/列表(PR2)", plan_id=str(plan_id or ""), limit=int(limit or 50), offset=int(offset or 0)):
        pool = await get_pool(request)
        try:
            runs = await _list_runs(pool, plan_id=(plan_id or None), limit=limit, offset=offset)
            biz.ok("✅ 已获取执行记录(PR2)", count=len(runs or []), plan_id=str(plan_id or ""))
            return resp_ok({"runs": runs, "plan_id": plan_id or None, "limit": limit, "offset": offset})
        except Exception as e:
            biz.fail(
                "❌ 获取执行记录失败(PR2)：运行记录接口返回异常。建议：检查 SQLite 连接/权限、以及 crawler.crawler_runs 表是否已初始化。",
                plan_id=str(plan_id or ""),
                limit=int(limit or 50),
                offset=int(offset or 0),
                exc_info=True,
                exc=e,
            )
            raise HTTPException(status_code=500, detail={"error": "runs_list_failed", "message": str(e)}) from e
