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
    **_unused: Any,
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


async def get_run(*, request: Any, run_id: str, get_pool: Any, resp_ok: Any, **_unused: Any) -> dict[str, Any]:
    from crawler.runs.store import get_run as _get_run

    with biz.entry(domain="NSFW", action="执行记录/详情(PR2)", run_id=str(run_id)):
        pool = await get_pool(request)
        try:
            run = await _get_run(pool, run_id)
        except Exception as e:
            biz.fail(
                "❌ 获取执行记录详情失败(PR2)：建议检查 run_id 是否有效、以及数据库连接/表结构是否就绪。",
                run_id=str(run_id),
                exc_info=True,
                exc=e,
            )
            raise HTTPException(status_code=500, detail={"error": "run_get_failed", "message": str(e)}) from e

        if not run:
            biz.warn(
                "⚠️ 未找到执行记录(PR2)：run_id 不存在或已被清理。建议：请确认 run_id 是否正确；如为旧记录可忽略。",
                run_id=str(run_id),
            )
            raise HTTPException(status_code=404, detail={"error": "RUN_NOT_FOUND", "run_id": run_id})

        biz.ok("✅ 已获取执行记录详情(PR2)", run_id=str(run_id))
        return resp_ok(run)


async def list_run_jobs(
    *,
    request: Any,
    run_id: str,
    limit: int = 200,
    offset: int = 0,
    get_pool: Any,
    resp_ok: Any,
    **_unused: Any,
) -> dict[str, Any]:
    from crawler.runs.store import list_run_jobs as _list_run_jobs

    with biz.entry(domain="NSFW", action="执行记录/任务列表(PR2)", run_id=str(run_id), limit=int(limit or 200), offset=int(offset or 0)):
        pool = await get_pool(request)
        try:
            jobs = await _list_run_jobs(pool, run_id=run_id, limit=limit, offset=offset)
            biz.ok("✅ 已获取执行记录任务列表(PR2)", run_id=str(run_id), count=len(jobs or []))
            return resp_ok({"run_id": run_id, "jobs": jobs, "limit": limit, "offset": offset})
        except Exception as e:
            biz.fail(
                "❌ 获取执行记录任务列表失败(PR2)：建议检查 crawler.crawler_jobs 表字段是否包含 run_id，以及数据库权限是否允许查询。",
                run_id=str(run_id),
                limit=int(limit or 200),
                offset=int(offset or 0),
                exc_info=True,
                exc=e,
            )
            raise HTTPException(status_code=500, detail={"error": "run_jobs_list_failed", "message": str(e)}) from e
