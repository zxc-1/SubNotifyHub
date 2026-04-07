from __future__ import annotations

import importlib
import importlib.util

import pytest


def _load_module(module_name: str, *, hint: str):
    spec = importlib.util.find_spec(module_name)
    assert spec is not None, hint
    return importlib.import_module(module_name)


@pytest.mark.asyncio
async def test_hdhive_workflow_separates_planner_lock_and_executor() -> None:
    workflow_module = _load_module(
        "core.services.hdhive_checkin",
        hint="缺少 core.services.hdhive_checkin，Task 15 workflow 尚未落地",
    )
    planner_module = _load_module(
        "core.services.hdhive_checkin_planner",
        hint="缺少 core.services.hdhive_checkin_planner，Task 15 planner owner 尚未拆出",
    )
    lock_module = _load_module(
        "core.services.hdhive_checkin_lock",
        hint="缺少 core.services.hdhive_checkin_lock，Task 15 lock owner 尚未拆出",
    )
    executor_module = _load_module(
        "core.services.hdhive_checkin_executor",
        hint="缺少 core.services.hdhive_checkin_executor，Task 15 executor owner 尚未拆出",
    )

    class _Planner:
        async def plan(self):
            return planner_module.HDHiveCheckinPlan(
                mode="random",
                should_continue_loop=True,
                should_execute=True,
            )

    class _Lock:
        async def acquire(self, *, plan):
            assert plan.mode == "random"
            return lock_module.HDHiveCheckinLockDecision(should_execute=True)

    class _Executor:
        async def execute(self, *, plan):
            assert plan.mode == "random"
            return executor_module.HDHiveCheckinExecutionResult(results=[{"ok": True, "username": "dala"}])

    result = await workflow_module.run_hdhive_checkin_workflow(
        planner=_Planner(),
        lock_owner=_Lock(),
        executor=_Executor(),
    )

    assert result.owner_chain == ["planner", "lock", "executor"]
    assert result.executed is True
    assert result.results == [{"ok": True, "username": "dala"}]
