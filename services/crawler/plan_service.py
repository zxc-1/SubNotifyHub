from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from core.bool_flags import parse_bool_flag
from core.logging import get_biz_logger
from crawler.plans.store import _norm_keywords as _store_norm_keywords
from services.crawler.handler_context import CrawlerHandlerContext, ensure_response_envelope

biz = get_biz_logger(__name__)


def _clean_str_list(value: Any) -> list[str]:
    return [str(item).strip() for item in (value or []) if str(item).strip()]


def _runtime_plan_config() -> dict[str, Any]:
    from crawler.config import load_crawler_config

    cfg = load_crawler_config()
    return {
        "crawler": {"sources": _clean_str_list(getattr(cfg, "sources", ()))},
        "planner": {
            "enabled": bool(getattr(cfg, "planner_enabled", False)),
            "cron": str(getattr(cfg, "planner_cron", "") or "0 3 * * *"),
        },
        "sehuatang": {
            "sections": _clean_str_list(getattr(cfg, "sehuatang_sections", ())),
            "discover_mode": str(getattr(cfg, "sehuatang_discover_mode", "") or "stop_tid"),
            "page_limit": int(getattr(cfg, "sehuatang_page_limit", 9) or 9),
        },
        "t66y": {"sections": _clean_str_list(getattr(cfg, "t66y_sections", ()))},
        "x1080x": {"sections": _clean_str_list(getattr(cfg, "x1080x_sections", ()))},
    }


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
            overrides = overrides if isinstance(overrides, dict) else {}
            plan_cfg = self.deep_merge(_runtime_plan_config(), overrides)
            override_crawler_cfg = overrides.get("crawler") if isinstance(overrides.get("crawler"), dict) else {}
            explicit_sources = "sources" in override_crawler_cfg
            crawler_cfg = override_crawler_cfg if explicit_sources else plan_cfg.get("crawler")
            planner_cfg = overrides.get("planner") if "planner" in overrides else plan_cfg.get("planner")
            sources0 = (crawler_cfg or {}).get("sources") or ["sehuatang"]
            sources = list(normalize_sources(_clean_str_list(sources0)))
            if not sources:
                sources = ["sehuatang"]

            source_cfg_root = overrides if explicit_sources else plan_cfg
            sections: dict[str, list[str]] = {}
            if "sehuatang" in sources:
                se = (source_cfg_root.get("sehuatang") if isinstance(source_cfg_root, dict) else {}) or {}
                sections["sehuatang"] = _clean_str_list(se.get("sections"))
            if "t66y" in sources:
                t = (source_cfg_root.get("t66y") if isinstance(source_cfg_root, dict) else {}) or {}
                sections["t66y"] = _clean_str_list(t.get("sections"))
            if "x1080x" in sources:
                x = (source_cfg_root.get("x1080x") if isinstance(source_cfg_root, dict) else {}) or {}
                sections["x1080x"] = _clean_str_list(x.get("sections"))

            se_cfg = (source_cfg_root.get("sehuatang") if isinstance(source_cfg_root, dict) else {}) or {}
            defaults = {
                "enabled": True,
                "sources": sources,
                "sections": sections,
                "discover_mode": str(se_cfg.get("discover_mode") or "stop_tid"),
                "page_limit": int(se_cfg.get("page_limit") or 9),
                "cron_enabled": parse_bool_flag((planner_cfg or {}).get("enabled", False), default=False),
                "cron_expr": str((planner_cfg or {}).get("cron") or "0 3 * * *"),
            }
            await ensure_default_plan(pool, name="默认计划", defaults=defaults)

            plans = await list_plans(pool)

            return ensure_response_envelope(
                self.context.resp_ok({"plans": plans}),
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
            cron_enabled = parse_bool_flag(body.get("cron_enabled", False), default=False)
            cron_expr = str(body.get("cron_expr") or "0 3 * * *")
            enabled = parse_bool_flag(body.get("enabled", True), default=True)
            keywords = _store_norm_keywords(body.get("keywords"))

            plan_id = await create_plan_record(
                pool,
                name=name,
                enabled=enabled,
                sources=sources,
                sections=sections,
                keywords=keywords,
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
            if "keywords" in normalized_patch:
                normalized_patch["keywords"] = _store_norm_keywords(normalized_patch.get("keywords"))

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
