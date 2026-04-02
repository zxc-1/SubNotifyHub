from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from core.logging import get_biz_logger
from core.suppress import suppress

biz = get_biz_logger(__name__)


async def run_once(
    *,
    request: Any,
    get_pool: Any,
    read_overrides: Any,
    resp_ok: Any,
    **_unused: Any,
) -> dict[str, Any]:
    with biz.entry(domain="NSFW", action="用户触发/run_once(PR2)", group_title="crawler_run_once"):
        try:
            from crawler.plans.store import get_plan, list_plans
            from crawler.runtime import run_plan_once

            biz.step("收到请求：立即执行一轮采集（PR2：计划维度）")
            pool = await get_pool(request)

            plan_id = None
            try:
                overrides = read_overrides()
                cand = str((overrides or {}).get("ui", {}).get("active_plan_id") or "").strip()
                if cand:
                    p = await get_plan(pool, plan_id=cand)
                    if p:
                        plan_id = cand
            except Exception as e:
                biz.warn(
                    "⚠️ 读取 active_plan_id 失败：将自动回退到默认启用计划。建议：检查 overrides.json/数据库连接与权限。",
                    exc=e,
                )

            if not plan_id:
                plans = await list_plans(pool)
                for p in plans:
                    if bool(p.get("enabled")):
                        plan_id = str(p.get("id"))
                        break

            if not plan_id:
                raise RuntimeError("no enabled plan found")

            biz.step("触发计划立即执行(PR2)", plan_id=str(plan_id))
            res = await run_plan_once(request.app.state, plan_id=str(plan_id))
            biz.ok("✅ 已完成：计划已执行一次(PR2)", plan_id=str(plan_id), run_id=str(res.get("run_id") or ""))
            return resp_ok(res)
        except Exception as e:
            biz.fail(
                "❌ 立即执行失败(PR2)：计划 run_once 未完成。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。",
                exc_info=True,
                exc=e,
            )
            raise HTTPException(status_code=500, detail={"error": "run_once_failed", "message": str(e)}) from e


async def run_plan_once(*, request: Any, plan_id: str, resp_ok: Any, **_unused: Any) -> dict[str, Any]:
    with biz.entry(domain="NSFW", action="用户触发/plan_run_once(PR2)", plan_id=str(plan_id)):
        try:
            from crawler.runtime import run_plan_once

            biz.step("收到请求：对单个计划立即执行一次(PR2)")
            res = await run_plan_once(request.app.state, plan_id=str(plan_id))
            biz.ok("✅ 已完成：计划已执行一次(PR2)", plan_id=str(plan_id), run_id=str(res.get("run_id") or ""))
            return resp_ok(res)
        except Exception as e:
            biz.fail(
                "❌ 计划立即执行失败(PR2)：详情见字段。建议：查看异常堆栈与 run_id/plan_id 相关字段定位原因。",
                plan_id=str(plan_id),
                exc_info=True,
                exc=e,
            )
            raise HTTPException(status_code=500, detail={"error": "plan_run_once_failed", "message": str(e)}) from e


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


async def validate_cron(*, expr: str, resp_ok: Any, resp_err: Any, **_unused: Any) -> dict[str, Any]:
    from datetime import datetime

    from crawler.scheduler.cron import next_run_after, validate_cron_expr

    ok, err = validate_cron_expr(expr)
    if not ok:
        return resp_err("INVALID_CRON", err or "invalid_cron")

    runs: list[str] = []
    try:
        cur = datetime.now().replace(second=0, microsecond=0)
        for _ in range(5):
            cur = next_run_after(expr, after=cur)
            runs.append(cur.isoformat())
    except Exception:
        runs = []

    return resp_ok({"next_runs": runs})


async def test_115(*, request: Any, cookie: str, resp_err: Any, **_unused: Any) -> dict[str, Any]:
    from os import getenv

    from services.cloud115.usecases import Cloud115Usecase

    cookie = (cookie or "").strip() or (getenv("CLOUD115_COOKIE") or "").strip()
    if not cookie:
        return resp_err("MISSING_COOKIE", "未配置 115 cookie：请设置环境变量 CLOUD115_COOKIE")

    uc = Cloud115Usecase(request)
    return await uc.test_cookie(cookie=cookie)


async def test_cd2(*, cfg: dict[str, Any] | None = None, resp_ok: Any, resp_err: Any, **_unused: Any) -> dict[str, Any]:
    try:
        from crawler.config import load_crawler_config
        from integrations.cd2_client import Cd2Client, Cd2Config, Cd2Error

        cur = load_crawler_config()
        d = (cfg or {}) or {}
        deliver = d or {}

        base_url = (deliver.get("base_url") or deliver.get("url") or cur.deliver_cd2_base_url or cur.deliver_cd2_url or "").strip()
        mode = (deliver.get("mode") or cur.deliver_cd2_mode or "cloudapi").strip() or "cloudapi"

        cli = Cd2Client(
            Cd2Config(
                mode=mode,
                base_url=base_url,
                username=(deliver.get("username") or cur.deliver_cd2_username or "").strip(),
                password=(deliver.get("password") or cur.deliver_cd2_password or "").strip(),
                grpc_addr=(deliver.get("grpc_addr") or cur.deliver_cd2_grpc_addr or "").strip(),
                token=(deliver.get("token") or deliver.get("api_key") or cur.deliver_cd2_token or cur.deliver_cd2_api_key or "").strip(),
                default_dir=(cur.deliver_cd2_save_path or "").strip(),
                auto_mkdir=bool(deliver.get("auto_mkdir") if "auto_mkdir" in deliver else cur.deliver_cd2_auto_mkdir),
                cloud_name=str(deliver.get("cloud_name") or deliver.get("cloudName") or cur.deliver_cd2_cloud_name or "").strip(),
                cloud_account_id=str(deliver.get("cloud_account_id") or deliver.get("cloudAccountId") or cur.deliver_cd2_cloud_account_id or "").strip(),
            )
        )

        await cli.verify()
        return resp_ok("OK", "✅ CD2 可用：已成功连接并读取根目录")
    except Cd2Error as e:
        return resp_err("CD2_INVALID", str(e))
    except Exception as e:
        return resp_err("CD2_TEST_FAILED", f"CD2 测试失败：{e}")


async def cleanup(*, request: Any, days: int = 30, get_pool: Any, resp_ok: Any, **_unused: Any) -> dict[str, Any]:
    pool = await get_pool(request)
    try:
        await pool.execute("DELETE FROM public.article WHERE create_time < datetime('now', '-' || $1 || ' days')", days)
    except Exception as exc:
        suppress(site="services/crawler/usecases:cleanup:delete_articles", exc=exc, logger=biz, fallback=None)
    try:
        await pool.execute("SELECT 1")
    except Exception as exc:
        suppress(site="services/crawler/usecases:cleanup:pool_probe", exc=exc, logger=biz, fallback=None)
    return resp_ok()
