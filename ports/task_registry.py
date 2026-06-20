"""TaskRegistry access port.

Why this exists
---------------
Telegram bot/feature layers frequently need to spawn background tasks without
importing the FastAPI app object. The app already owns a :class:`core.task_registry.TaskRegistry`
instance (wired during bootstrap), so we expose it via this small port.

Design goals:
- Keep ports pure (define access helpers only)
- Fail-safe but observable: if the registry is missing, callers can degrade to
  ``core.task_registry.create_task_logged`` while emitting a clear business log.
"""

from __future__ import annotations

from typing import Optional

from core.logging import get_biz_logger
from core.task_registry import TaskRegistry

biz = get_biz_logger(__name__)

_REG: Optional[TaskRegistry] = None


def set_task_registry(reg: TaskRegistry | None) -> None:
    """Bind the process-wide TaskRegistry."""

    global _REG
    _REG = reg


def clear_task_registry(expected: TaskRegistry | None = None) -> bool:
    """Clear the process-wide TaskRegistry if it still matches ``expected``."""

    global _REG
    if expected is not None and _REG is not expected:
        return False
    _REG = None
    return True


def get_task_registry_optional() -> Optional[TaskRegistry]:
    """Return TaskRegistry if available."""

    return _REG


def get_task_registry() -> TaskRegistry:
    reg = get_task_registry_optional()
    if reg is None:
        raise RuntimeError(
            "TaskRegistry 未注入：无法获取后台任务注册器。"
            "可能原因：启动流程未完成 wiring，或 bootstrap 未调用 ports.task_registry.set_task_registry。"
            "影响：后台任务将无法被统一收拢到 shutdown，可能造成退出时悬挂任务。"
            "建议：在 bootstrap 生命周期中创建 TaskRegistry 后立刻注入。"
        )
    return reg
