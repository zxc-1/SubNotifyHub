from __future__ import annotations

import inspect
from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException

from core.bool_flags import parse_bool_flag
from core.logging import get_biz_logger
from services.crawler.handler_context import CrawlerHandlerContext

biz = get_biz_logger(__name__)


def _require_run_service(
    *,
    handler_name: str,
    run_service: "CrawlerRunService" | None,
    legacy_kwargs: dict[str, Any],
) -> "CrawlerRunService":
    if legacy_kwargs:
        legacy_keys = ", ".join(sorted(legacy_kwargs))
        raise TypeError(f"{handler_name}() 仅接受 run_service；旧参数 {legacy_keys} 已移除，请先构造 CrawlerRunService 再调用。")
    if run_service is None:
        raise TypeError(f"{handler_name}() 缺少必需参数 run_service；请先构造 CrawlerRunService 再调用。")
    return run_service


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
        auto_mkdir=parse_bool_flag(
            deliver.get("auto_mkdir") if "auto_mkdir" in deliver else current_cfg.deliver_cd2_auto_mkdir,
            default=True,
        ),
        cloud_name=str(deliver.get("cloud_name") or deliver.get("cloudName") or current_cfg.deliver_cd2_cloud_name or "").strip(),
        cloud_account_id=str(deliver.get("cloud_account_id") or deliver.get("cloudAccountId") or current_cfg.deliver_cd2_cloud_account_id or "").strip(),
    )


async def _close_client_best_effort(client: Any) -> None:
    if client is None:
        return
    for name in ("aclose", "close"):
        close = getattr(client, name, None)
        if not callable(close):
            continue
        try:
            result = close()
            if inspect.isawaitable(result):
                await result
        except Exception:
            return
        return


async def _get_plan_for_run_notification(app_state: Any, plan_id: str) -> dict[str, Any] | None:
    from crawler import runtime as crawler_runtime
    from crawler.plans.store import get_plan

    pool = await crawler_runtime.ensure_pool(app_state)
    return await get_plan(pool, plan_id=str(plan_id))


def _format_crawl_notification_summary(result: dict[str, Any], plan: dict[str, Any] | None) -> dict[str, Any]:
    from crawler.notify import build_crawl_report

    return build_crawl_report(result, plan, plan_name_in_tail=True)


async def _notify_after_run_ends(app_state: Any, result: dict[str, Any]) -> None:
    """立即运行返回时这一轮还没跑完：等后台 worker 跑完剩下的作业再发「采集完成」，数字取整轮的汇总。"""
    from crawler import runtime as crawler_runtime

    run_id = str(result.get("run_id") or "")
    try:
        final = await crawler_runtime.wait_for_run_end(app_state, run_id=run_id)
    except Exception as exc:
        biz.warn(
            "⚠️ 等立即运行的这一轮跑完时出错：采集完成通知按当前进度发出。建议：查看错误字段，到任务页看这一轮的结果。",
            run_id=run_id,
            exc=exc,
            exc_info=True,
        )
        final = {}
    await _notify_crawl_run_finished_best_effort(app_state, {**result, **final})


async def _notify_when_run_ends(app_state: Any, result: dict[str, Any]) -> None:
    """跑完了马上发通知；还没跑完就放到后台等，接口照常立刻返回（等多久取决于剩下的作业）。"""
    if str(result.get("run_status") or "") != "running":
        await _notify_crawl_run_finished_best_effort(app_state, result)
        return
    from core.exceptions.base import ConfigurationError
    from core.task_registry import create_task_logged
    from ports.task_registry import get_task_registry_optional

    name = f"crawler_run_notify:{result.get('run_id') or ''}"
    reg = get_task_registry_optional()
    if reg is not None:
        try:
            await reg.create_task(_notify_after_run_ends(app_state, result), name=name)
            return
        except (ConfigurationError, RuntimeError) as exc:
            biz.warn(
                "⚠️ 登记后台任务失败（可能正在停服）：已改为直接起任务，等这一轮跑完再发采集完成通知。建议：服务正常运行时频繁出现请查看错误字段。",
                run_id=result.get("run_id"),
                exc=exc,
            )
    create_task_logged(_notify_after_run_ends(app_state, result), name=name, log=biz)


async def _notify_crawl_run_finished_best_effort(app_state: Any, result: dict[str, Any]) -> None:
    try:
        from crawler import notify as crawler_notify

        plan_id = str(result.get("plan_id") or "").strip()
        plan = await _get_plan_for_run_notification(app_state, plan_id) if plan_id else None
        text = crawler_notify.format_crawl_message(_format_crawl_notification_summary(result, plan))
        await crawler_notify.send_tg(text)
    except Exception as exc:
        biz.warn(
            "⚠️ 采集完成通知发送失败：已忽略，不影响本次 run 成功结果。",
            exc=exc,
            exc_info=True,
        )


@dataclass(slots=True)
class CrawlerRunService:
    # 当前由本模块收口 run 行为；handler 仅保留薄包装，避免继续传 function bag。
    context: CrawlerHandlerContext

    async def run_plan_once(self, *, plan_id: str) -> dict[str, Any]:
        crawler_runtime: Any | None = None
        request = self.context.request
        if request is None:
            raise TypeError("request is required")

        with biz.entry(domain="NSFW", action="用户触发/plan_run_once(PR2)", plan_id=str(plan_id)):
            try:
                from crawler import runtime as crawler_runtime

                biz.step("收到请求：对单个计划立即执行一次(PR2)")
                result = await crawler_runtime.run_plan_once(request.app.state, plan_id=str(plan_id))
                biz.ok("✅ 已完成：计划已执行一次(PR2)", plan_id=str(plan_id), run_id=str(result.get("run_id") or ""))
                await _notify_when_run_ends(request.app.state, result)
                return self.context.resp_ok(result)
            except HTTPException:
                raise
            except Exception as exc:
                if crawler_runtime is not None and isinstance(exc, crawler_runtime.PlanRunBusyError):
                    # 正常结果：定时 run 或上一次立即运行还在抓（或在等重试、重试已提前），本次没另起一轮；不发「采集完成」通知
                    owner = crawler_runtime.busy_run_owner(exc.trigger)
                    biz.set_result("warn", f"⚠️ 立即运行没有另起一轮：该计划的{owner}还没结束", 在跑run=exc.run_id, 触发=exc.trigger, 等重试=exc.retry_jobs)
                    return self.context.resp_err("PLAN_RUN_BUSY", exc.user_message(), details=exc.details())
                if crawler_runtime is not None and isinstance(exc, crawler_runtime.PlanNotFoundError):
                    biz.fail(
                        "❌ 计划立即执行失败(PR2)：采集计划不存在。建议：检查 plan_id 是否有效，或先重新同步计划列表。",
                        plan_id=str(plan_id),
                        exc_info=True,
                        exc=exc,
                    )
                    raise HTTPException(status_code=404, detail={"error": "plan_not_found", "message": str(exc)}) from exc
                biz.fail(
                    "❌ 计划立即执行失败(PR2)：详情见字段。建议：查看异常堆栈与 run_id/plan_id 相关字段定位原因。",
                    plan_id=str(plan_id),
                    exc_info=True,
                    exc=exc,
                )
                raise HTTPException(status_code=500, detail={"error": "plan_run_once_failed", "message": str(exc)}) from exc

    async def test_cd2(self, *, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
        cli: Any | None = None
        try:
            from crawler.config import load_crawler_config
            from integrations.cd2_client import Cd2Client, Cd2Config, Cd2Error
        except Exception as exc:
            return self.context.resp_err("CD2_TEST_FAILED", f"CD2 测试失败：{exc}")

        try:
            current_cfg = load_crawler_config()
            cd2_config = _build_test_cd2_config(cfg=cfg, current_cfg=current_cfg, cd2_config_cls=Cd2Config)
            cli = Cd2Client(cd2_config)

            verified = await cli.verify()
            probed_path = str((verified or {}).get("path") or "/")
            message = f"✅ CD2 可用：已连接并读取目录 {probed_path}"
            missing_dir = str((verified or {}).get("missing_dir") or "")
            if missing_dir:
                message += f"；保存目录 {missing_dir} 还不存在，第一次投递时会自动创建"
            return self.context.resp_ok({"status": "OK", "message": message})
        except Cd2Error as exc:
            return self.context.resp_err("CD2_INVALID", str(exc))
        except Exception as exc:
            return self.context.resp_err("CD2_TEST_FAILED", f"CD2 测试失败：{exc}")
        finally:
            await _close_client_best_effort(cli)


async def run_plan_once(
    *,
    run_service: CrawlerRunService | None = None,
    plan_id: str,
    **legacy_kwargs: Any,
) -> dict[str, Any]:
    return await _require_run_service(
        handler_name="run_plan_once",
        run_service=run_service,
        legacy_kwargs=legacy_kwargs,
    ).run_plan_once(plan_id=plan_id)


async def test_cd2(
    *,
    run_service: CrawlerRunService | None = None,
    cfg: dict[str, Any] | None = None,
    **legacy_kwargs: Any,
) -> dict[str, Any]:
    return await _require_run_service(
        handler_name="test_cd2",
        run_service=run_service,
        legacy_kwargs=legacy_kwargs,
    ).test_cd2(cfg=cfg)
