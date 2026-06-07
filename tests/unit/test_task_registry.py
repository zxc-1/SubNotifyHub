"""后台任务工具回归测试。"""

from __future__ import annotations

import asyncio
import gc

import pytest

from core.exceptions.base import ConfigurationError
from core.task_registry import TaskRegistry, create_task_logged


def run_async(coro):
    """运行异步协程的辅助函数"""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def test_create_task_logged_closes_inner_coroutine_when_cancelled_before_first_step(
    recwarn,
):
    """任务刚创建就取消时，不应泄漏被 wrapper 包住的内层 coroutine。"""

    async def inner():
        await asyncio.sleep(0)

    async def run_test():
        task = create_task_logged(inner(), name="cancel-before-start")
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    run_async(run_test())
    gc.collect()

    warnings = [str(warning.message) for warning in recwarn]
    assert not any("was never awaited" in message for message in warnings)


def test_task_registry_closes_coroutine_when_rejecting_after_shutdown(recwarn) -> None:
    async def inner():
        await asyncio.sleep(0)

    async def run_test():
        reg = TaskRegistry()
        await reg.shutdown()
        with pytest.raises(ConfigurationError, match="TaskRegistry is closed"):
            await reg.create_task(inner(), name="closed-registry")

    run_async(run_test())
    gc.collect()

    warnings = [str(warning.message) for warning in recwarn]
    assert not any("was never awaited" in message for message in warnings)
