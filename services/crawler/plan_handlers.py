from __future__ import annotations

from typing import Any

from services.crawler.plan_service import CrawlerPlanService


async def list_plans(*, plan_service: CrawlerPlanService) -> dict[str, Any]:
    return await plan_service.list_plans()


async def create_plan(*, plan_service: CrawlerPlanService, body: dict[str, Any]) -> dict[str, Any]:
    return await plan_service.create_plan(body=body)


async def update_plan(*, plan_service: CrawlerPlanService, plan_id: str, patch: dict[str, Any]) -> dict[str, Any]:
    return await plan_service.update_plan(plan_id=plan_id, patch=patch)


async def delete_plan(*, plan_service: CrawlerPlanService, plan_id: str) -> dict[str, Any]:
    return await plan_service.delete_plan(plan_id=plan_id)


async def apply_plan(*, plan_service: CrawlerPlanService, plan_id: str) -> dict[str, Any]:
    return await plan_service.apply_plan(plan_id=plan_id)
