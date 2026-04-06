from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from core.logging import get_biz_logger
from services.crawler.handler_context import CrawlerHandlerContext, ensure_response_envelope

biz = get_biz_logger(__name__)


@dataclass(slots=True)
class CrawlerPlanService:
    context: CrawlerHandlerContext
    read_overrides: Callable[[], dict[str, Any]]
    write_overrides: Callable[[dict[str, Any]], None]
    deep_merge: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]

    async def list_plans(self) -> dict[str, Any]:
        """列出采集计划，并确保默认计划存在。"""
        from crawler.config import normalize_sources
        from crawler.plans.store import ensure_default_plan, list_plans

        with biz.entry(domain="NSFW", action="采集计划/列表", group_title="crawler_plans_list"):
            pool = await self.context.get_pool(self.context.request)

            overrides = self.read_overrides()
            crawler_cfg = overrides.get("crawler") if isinstance(overrides, dict) else {}
            planner_cfg = overrides.get("planner") if isinstance(overrides, dict) else {}
            sources0 = (crawler_cfg or {}).get("sources") or ["sehuatang"]
            sources = list(normalize_sources([str(x).strip() for x in (sources0 or []) if str(x).strip()]))
            if not sources:
                sources = ["sehuatang"]

            sections: dict[str, list[str]] = {}
            if "sehuatang" in sources:
                se = (overrides.get("sehuatang") if isinstance(overrides, dict) else {}) or {}
                sections["sehuatang"] = [str(x).strip() for x in (se.get("sections") or []) if str(x).strip()]
            if "t66y" in sources:
                t = (overrides.get("t66y") if isinstance(overrides, dict) else {}) or {}
                sections["t66y"] = [str(x).strip() for x in (t.get("sections") or []) if str(x).strip()]
            if "x1080x" in sources:
                x = (overrides.get("x1080x") if isinstance(overrides, dict) else {}) or {}
                sections["x1080x"] = [str(x).strip() for x in (x.get("sections") or []) if str(x).strip()]

            defaults = {
                "enabled": True,
                "sources": sources,
                "sections": sections,
                "discover_mode": str(((overrides.get("sehuatang") or {}).get("discover_mode") if isinstance(overrides, dict) else None) or "stop_tid"),
                "page_limit": int(((overrides.get("sehuatang") or {}).get("page_limit") if isinstance(overrides, dict) else None) or 9),
                "cron_enabled": bool((planner_cfg or {}).get("enabled", False)),
                "cron_expr": str((planner_cfg or {}).get("cron") or "0 3 * * *"),
            }
            await ensure_default_plan(pool, name="默认计划", defaults=defaults)

            plans = await list_plans(pool)
            active_plan_id = None
            ui_cfg = overrides.get("ui") if isinstance(overrides, dict) else {}
            if isinstance(ui_cfg, dict):
                active_plan_id = str(ui_cfg.get("active_plan_id") or "").strip() or None

            return ensure_response_envelope(
                self.context.resp_ok({"plans": plans, "active_plan_id": active_plan_id}),
                resp_ok=self.context.resp_ok,
            )

    async def create_plan(self, *, body: dict[str, Any]) -> dict[str, Any]:
        from crawler.config import normalize_sources
        from crawler.plans.store import create_plan as create_plan_record
        from crawler.plans.store import get_plan

        with biz.entry(domain="NSFW", action="采集计划/创建", group_title="crawler_plan_create"):
            pool = await self.context.get_pool(self.context.request)

            name = str(body.get("name") or "").strip() or "未命名计划"
            sources0 = body.get("sources") or ["sehuatang"]
            sources = list(normalize_sources([str(x).strip() for x in (sources0 or []) if str(x).strip()]))
            if not sources:
                sources = ["sehuatang"]

            sections = body.get("sections") if isinstance(body.get("sections"), dict) else {}
            discover_mode = str(body.get("discover_mode") or "stop_tid")
            page_limit = int(body.get("page_limit") or 9)
            cron_enabled = bool(body.get("cron_enabled", False))
            cron_expr = str(body.get("cron_expr") or "0 3 * * *")
            enabled = bool(body.get("enabled", True))

            plan_id = await create_plan_record(
                pool,
                name=name,
                enabled=enabled,
                sources=sources,
                sections=sections,
                discover_mode=discover_mode,
                page_limit=page_limit,
                cron_enabled=cron_enabled,
                cron_expr=cron_expr,
            )
            biz.ok("✅ 采集计划已创建", plan_id=plan_id, plan_name=name)
            plan = await get_plan(pool, plan_id)
            return ensure_response_envelope(self.context.resp_ok({"plan": plan}), resp_ok=self.context.resp_ok)

    async def update_plan(self, *, plan_id: str, patch: dict[str, Any]) -> dict[str, Any]:
        from crawler.config import normalize_sources
        from crawler.plans.store import get_plan
        from crawler.plans.store import update_plan as update_plan_record

        with biz.entry(domain="NSFW", action="采集计划/更新", group_title="crawler_plan_update", plan_id=plan_id):
            pool = await self.context.get_pool(self.context.request)

            normalized_patch = dict(patch or {})
            if "sources" in normalized_patch:
                sources0 = normalized_patch.get("sources") or []
                normalized_patch["sources"] = list(normalize_sources([str(x).strip() for x in (sources0 or []) if str(x).strip()]))
                if not normalized_patch["sources"]:
                    normalized_patch["sources"] = ["sehuatang"]

            await update_plan_record(pool, plan_id, normalized_patch)
            plan = await get_plan(pool, plan_id)
            if not plan:
                return ensure_response_envelope(self.context.resp_err("NOT_FOUND", "plan_not_found"), resp_ok=self.context.resp_ok)
            biz.ok("✅ 采集计划已更新", plan_id=plan_id)
            return ensure_response_envelope(self.context.resp_ok({"plan": plan}), resp_ok=self.context.resp_ok)

    async def delete_plan(self, *, plan_id: str) -> dict[str, Any]:
        from crawler.plans.store import delete_plan as delete_plan_record

        with biz.entry(domain="NSFW", action="采集计划/删除", group_title="crawler_plan_delete", plan_id=plan_id):
            pool = await self.context.get_pool(self.context.request)
            await delete_plan_record(pool, plan_id)
            biz.ok("✅ 采集计划已删除", plan_id=plan_id)
            return ensure_response_envelope(self.context.resp_ok({"deleted": True}), resp_ok=self.context.resp_ok)

    async def apply_plan(self, *, plan_id: str) -> dict[str, Any]:
        """将计划桥接到旧 overrides 运行时。"""
        from crawler.plans.store import get_plan

        with biz.entry(domain="NSFW", action="采集计划/设为当前", group_title="crawler_plan_apply", plan_id=plan_id):
            pool = await self.context.get_pool(self.context.request)
            plan = await get_plan(pool, plan_id)
            if not plan:
                return ensure_response_envelope(self.context.resp_err("NOT_FOUND", "plan_not_found"), resp_ok=self.context.resp_ok)

            sources = plan.get("sources") or ["sehuatang"]
            sections = plan.get("sections") or {}

            patch: dict[str, Any] = {
                "planner": {"enabled": bool(plan.get("cron_enabled", False)), "cron": str(plan.get("cron_expr") or "0 3 * * *")},
                "crawler": {"sources": sources},
                "ui": {"active_plan_id": plan_id},
            }

            if "sehuatang" in sources:
                patch["sehuatang"] = {
                    "sections": sections.get("sehuatang") or [],
                    "discover_mode": str(plan.get("discover_mode") or "stop_tid"),
                    "page_limit": int(plan.get("page_limit") or 9),
                }
            if "t66y" in sources:
                patch["t66y"] = {"sections": sections.get("t66y") or []}
            if "x1080x" in sources:
                patch["x1080x"] = {
                    "sections": sections.get("x1080x") or [],
                    "page_limit": int(plan.get("page_limit") or 9),
                }

            current = self.read_overrides()
            merged = self.deep_merge(current, patch)
            self.write_overrides(merged)
            biz.ok("✅ 已设为当前执行计划：旧版 run_once/定时将按该计划运行", plan_id=plan_id, plan_name=plan.get("name"))
            return ensure_response_envelope(
                self.context.resp_ok({"applied": True, "active_plan_id": plan_id}),
                resp_ok=self.context.resp_ok,
            )
