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


def _resolve_test_115_cookie(cookie: str) -> str:
    from os import getenv

    explicit_cookie = str(cookie or "").strip()
    if explicit_cookie:
        return explicit_cookie
    return str(getenv("CLOUD115_COOKIE") or "").strip()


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
                return self.context.resp_ok(result)
            except HTTPException:
                raise
            except Exception as exc:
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

    async def test_115(self, *, cookie: str) -> dict[str, Any]:
        from services.cloud115.usecases import Cloud115Usecase

        request = self.context.request
        if request is None:
            raise TypeError("request is required")

        resolved_cookie = _resolve_test_115_cookie(cookie)
        if not resolved_cookie:
            return self.context.resp_err("MISSING_COOKIE", "未配置 115 cookie：请设置环境变量 CLOUD115_COOKIE")

        uc = Cloud115Usecase(request)
        return await uc.test_cookie(cookie=resolved_cookie)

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

            await cli.verify()
            return self.context.resp_ok({"status": "OK", "message": "✅ CD2 可用：已成功连接并读取根目录"})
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


async def test_115(
    *,
    run_service: CrawlerRunService | None = None,
    cookie: str,
    **legacy_kwargs: Any,
) -> dict[str, Any]:
    return await _require_run_service(
        handler_name="test_115",
        run_service=run_service,
        legacy_kwargs=legacy_kwargs,
    ).test_115(cookie=cookie)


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
