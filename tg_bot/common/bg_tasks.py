"""TG Bot background task helpers.

This module implements the "薄前台 + 厚后台" pattern:
- Frontend handlers should ACK quickly and only enqueue background work.
- Background work runs in TaskRegistry when available.

Key rule: no silent swallow.
- Any exception inside background tasks MUST be logged with enough context.
"""

from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Optional

from core.logging import get_biz_logger
from core.task_registry import create_task_logged
from ports.task_registry import get_task_registry_optional

biz = get_biz_logger(__name__)


async def spawn_bg_task(
    coro: Awaitable[Any],
    *,
    name: str,
    domain: str,
    action: str,
    group_title: str | None = None,
    **ctx: Any,
) -> None:
    """Spawn a background task.

    Prefer TaskRegistry (for shutdown hygiene). If not available, degrade to
    create_task_logged.

    The spawned task is wrapped by a biz.entry group so duration_ms, ok/fail
    counters and trace fields are always present.
    """

    async def _runner() -> Any:
        with biz.entry(domain=str(domain), action=str(action), group_title=(group_title or f"{domain} {action}"), **ctx):
            return await coro

    reg = get_task_registry_optional()
    if reg is not None:
        try:
            await reg.create_task(_runner(), name=str(name))
            return
        except Exception:
            biz.warn(
                "⚠️ 注册后台任务失败：将降级为直接 create_task（不影响主流程）。影响：退出时可能存在悬挂任务。建议：检查 TaskRegistry 状态/是否已关闭。",
                task=name,
                exc_info=True,
            )

    # Degrade path
    try:
        create_task_logged(_runner(), name=str(name))
    except Exception:
        # This should be extremely rare (event loop broken). Still log.
        biz.fail(
            "❌ 创建后台任务失败：无法调度协程执行。影响：本次操作将无法继续。建议：检查事件循环/运行环境并重启服务。",
            task=name,
            exc_info=True,
        )


def create_task_logged_safe(coro: Awaitable[Any], *, name: str) -> Optional[asyncio.Task]:
    """Sync helper for places where awaiting spawn_bg_task is inconvenient."""

    try:
        return create_task_logged(coro, name=str(name))
    except Exception:
        biz.fail(
            "❌ 创建后台任务失败：无法调度协程执行。影响：本次操作将无法继续。建议：检查事件循环/运行环境并重启服务。",
            task=name,
            exc_info=True,
        )
        return None
