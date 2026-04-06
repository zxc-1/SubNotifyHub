from __future__ import annotations

from typing import Any

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)


async def resolve_run_once_plan_id(*, pool: Any, read_overrides: Any) -> str:
    from crawler.plans.store import get_plan, list_plans

    plan_id = None
    try:
        overrides = read_overrides()
        cand = str((overrides or {}).get("ui", {}).get("active_plan_id") or "").strip()
        if cand:
            plan = await get_plan(pool, plan_id=cand)
            if plan:
                plan_id = cand
    except Exception as e:
        biz.warn(
            "⚠️ 读取 active_plan_id 失败：将自动回退到默认启用计划。建议：检查 overrides.json/数据库连接与权限。",
            exc=e,
        )

    if not plan_id:
        plans = await list_plans(pool)
        for plan in plans:
            if bool(plan.get("enabled")):
                plan_id = str(plan.get("id"))
                break

    if not plan_id:
        raise RuntimeError("no enabled plan found")

    return str(plan_id)
