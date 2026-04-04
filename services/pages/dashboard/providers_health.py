from __future__ import annotations

from typing import Any

from services.pages.view_models import logger


def get_service_health(services: Any, name: str) -> dict[str, Any]:
    try:
        if isinstance(services, dict):
            value = services.get(name)
            if isinstance(value, dict):
                return value
    except Exception:
        logger.warn_once(
            "⚠️ 已忽略异常并继续执行：service health 读取发生异常，已降级继续（不影响主流程）。建议：如频繁出现请检查 dashboard_health 结构。",
            key=f"ignored:dashboard_service_health:{name}",
            site="dashboard.providers_health.get_service_health",
            exc_info=True,
        )
    return {}
