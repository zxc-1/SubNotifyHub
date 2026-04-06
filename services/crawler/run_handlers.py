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
            from crawler.runtime import run_plan_once
            from services.crawler.run_once_plan_selection import resolve_run_once_plan_id

            biz.step("收到请求：立即执行一轮采集（PR2：计划维度）")
            pool = await get_pool(request)
            plan_id = await resolve_run_once_plan_id(pool=pool, read_overrides=read_overrides)
            biz.step("触发计划立即执行(PR2)", plan_id=str(plan_id))
            res = await run_plan_once(request.app.state, plan_id=str(plan_id))
            biz.ok("✅ 已完成：计划已执行一次(PR2)", plan_id=str(plan_id), run_id=str(res.get("run_id") or ""))
            return resp_ok(res)
        except HTTPException as e:
            biz.fail(
                "❌ 立即执行失败(PR2)：计划 run_once 未完成。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。",
                exc_info=True,
                exc=e,
            )
            raise
        except Exception as e:
            biz.fail(
                "❌ 立即执行失败(PR2)：计划 run_once 未完成。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。",
                exc_info=True,
                exc=e,
            )
            raise HTTPException(status_code=500, detail={"error": "run_once_failed", "message": str(e)}) from e


async def run_plan_once(*, request: Any, plan_id: str, resp_ok: Any, **_unused: Any) -> dict[str, Any]:
    crawler_runtime: Any | None = None
    with biz.entry(domain="NSFW", action="用户触发/plan_run_once(PR2)", plan_id=str(plan_id)):
        try:
            from crawler import runtime as crawler_runtime

            biz.step("收到请求：对单个计划立即执行一次(PR2)")
            res = await crawler_runtime.run_plan_once(request.app.state, plan_id=str(plan_id))
            biz.ok("✅ 已完成：计划已执行一次(PR2)", plan_id=str(plan_id), run_id=str(res.get("run_id") or ""))
            return resp_ok(res)
        except HTTPException:
            raise
        except Exception as e:
            if crawler_runtime is not None and isinstance(e, crawler_runtime.PlanNotFoundError):
                biz.fail(
                    "❌ 计划立即执行失败(PR2)：采集计划不存在。建议：检查 plan_id 是否有效，或先重新同步计划列表。",
                    plan_id=str(plan_id),
                    exc_info=True,
                    exc=e,
                )
                raise HTTPException(status_code=404, detail={"error": "plan_not_found", "message": str(e)}) from e
            biz.fail(
                "❌ 计划立即执行失败(PR2)：详情见字段。建议：查看异常堆栈与 run_id/plan_id 相关字段定位原因。",
                plan_id=str(plan_id),
                exc_info=True,
                exc=e,
            )
            raise HTTPException(status_code=500, detail={"error": "plan_run_once_failed", "message": str(e)}) from e


def _validate_cron_expr_message(expr: str) -> str | None:
    from crawler.scheduler.cron import validate_cron_expr

    ok, err = validate_cron_expr(expr)
    return None if ok else err or "invalid_cron"


def _preview_next_runs(expr: str, *, count: int = 5, now_fn: Any | None = None) -> list[str]:
    from datetime import datetime

    from crawler.scheduler.cron import next_run_after

    current_now = now_fn or datetime.now
    runs: list[str] = []
    cur = current_now().replace(second=0, microsecond=0)
    for _ in range(count):
        cur = next_run_after(expr, after=cur)
        runs.append(cur.isoformat())
    return runs


async def validate_cron(*, expr: str, resp_ok: Any, resp_err: Any, **_unused: Any) -> dict[str, Any]:
    err = _validate_cron_expr_message(expr)
    if err is not None:
        return resp_err("INVALID_CRON", err)

    try:
        next_runs = _preview_next_runs(expr)
    except ValueError:
        next_runs = []

    return resp_ok({"next_runs": next_runs})


def _resolve_test_115_cookie(cookie: str) -> str:
    from os import getenv

    explicit_cookie = str(cookie or "").strip()
    if explicit_cookie:
        return explicit_cookie
    return str(getenv("CLOUD115_COOKIE") or "").strip()


async def test_115(*, request: Any, cookie: str, resp_err: Any, **_unused: Any) -> dict[str, Any]:
    from services.cloud115.usecases import Cloud115Usecase

    resolved_cookie = _resolve_test_115_cookie(cookie)
    if not resolved_cookie:
        return resp_err("MISSING_COOKIE", "未配置 115 cookie：请设置环境变量 CLOUD115_COOKIE")

    uc = Cloud115Usecase(request)
    return await uc.test_cookie(cookie=resolved_cookie)


def _build_test_cd2_config(*, cfg: dict[str, Any] | None, current_cfg: Any, cd2_config_cls: Any) -> Any:
    deliver = (cfg or {}) or {}
    mode = (deliver.get("mode") or current_cfg.deliver_cd2_mode or "cloudapi").strip() or "cloudapi"
    base_url = (
        str(deliver.get("base_url") or "").strip()
        or str(deliver.get("url") or "").strip()
        or str(current_cfg.deliver_cd2_base_url or "").strip()
        or str(current_cfg.deliver_cd2_url or "").strip()
    )
    token = (
        str(deliver.get("token") or "").strip()
        or str(deliver.get("api_key") or "").strip()
        or str(current_cfg.deliver_cd2_token or "").strip()
        or str(current_cfg.deliver_cd2_api_key or "").strip()
    )

    return cd2_config_cls(
        mode=mode,
        base_url=base_url,
        username=(deliver.get("username") or current_cfg.deliver_cd2_username or "").strip(),
        password=(deliver.get("password") or current_cfg.deliver_cd2_password or "").strip(),
        grpc_addr=(deliver.get("grpc_addr") or current_cfg.deliver_cd2_grpc_addr or "").strip(),
        token=token,
        default_dir=(current_cfg.deliver_cd2_save_path or "").strip(),
        auto_mkdir=bool(deliver.get("auto_mkdir") if "auto_mkdir" in deliver else current_cfg.deliver_cd2_auto_mkdir),
        cloud_name=str(deliver.get("cloud_name") or deliver.get("cloudName") or current_cfg.deliver_cd2_cloud_name or "").strip(),
        cloud_account_id=str(deliver.get("cloud_account_id") or deliver.get("cloudAccountId") or current_cfg.deliver_cd2_cloud_account_id or "").strip(),
    )


async def test_cd2(*, cfg: dict[str, Any] | None = None, resp_ok: Any, resp_err: Any, **_unused: Any) -> dict[str, Any]:
    try:
        from crawler.config import load_crawler_config
        from integrations.cd2_client import Cd2Client, Cd2Config, Cd2Error

        cur = load_crawler_config()
        cd2_config = _build_test_cd2_config(cfg=cfg, current_cfg=cur, cd2_config_cls=Cd2Config)
        cli = Cd2Client(cd2_config)

        await cli.verify()
        return resp_ok({"status": "OK", "message": "✅ CD2 可用：已成功连接并读取根目录"})
    except Cd2Error as e:
        return resp_err("CD2_INVALID", str(e))
    except Exception as e:
        return resp_err("CD2_TEST_FAILED", f"CD2 测试失败：{e}")


async def _delete_old_articles(*, pool: Any, days: int) -> None:
    await pool.execute("DELETE FROM public.article WHERE create_time < datetime('now', '-' || $1 || ' days')", days)


async def _probe_pool(*, pool: Any) -> None:
    await pool.execute("SELECT 1")


async def cleanup(*, request: Any, days: int = 30, get_pool: Any, resp_ok: Any, **_unused: Any) -> dict[str, Any]:
    pool = await get_pool(request)
    try:
        await _delete_old_articles(pool=pool, days=days)
    except Exception as exc:
        suppress(site="services/crawler/usecases:cleanup:delete_articles", exc=exc, logger=biz, fallback=None)
    try:
        await _probe_pool(pool=pool)
    except Exception as exc:
        suppress(site="services/crawler/usecases:cleanup:pool_probe", exc=exc, logger=biz, fallback=None)
    return resp_ok()
