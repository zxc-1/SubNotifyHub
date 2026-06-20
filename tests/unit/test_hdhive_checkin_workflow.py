from __future__ import annotations

import importlib
import importlib.util
from datetime import datetime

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


@pytest.mark.asyncio
async def test_hdhive_planner_invalid_cron_stops_loop_and_skips_execution() -> None:
    planner_module = _load_module(
        "core.services.hdhive_checkin_planner",
        hint="缺少 core.services.hdhive_checkin_planner，Task 15 planner owner 尚未拆出",
    )

    class _StopEvent:
        def is_set(self) -> bool:
            return False

        async def wait(self) -> None:
            raise AssertionError("无效 cron 不应进入 wait 分支")

    warnings: list[tuple[str, dict[str, object]]] = []

    class _Logger:
        def warn(self, message: str, **kwargs) -> None:
            warnings.append((message, kwargs))

    planner = planner_module.HDHiveCheckinPlanner(
        stop_evt=_StopEvent(),
        get_settings=lambda: type("Settings", (), {"HDHIVE_CHECKIN_SCHEDULE_MODE": "cron", "HDHIVE_CHECKIN_CRON": "bad cron"})(),
        validate_cron_expr=lambda expr: (False, f"invalid:{expr}"),
        next_run_after=lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("不应调用 next_run_after")),
        plan_next_random_run=lambda **kwargs: (_ for _ in ()).throw(AssertionError("不应进入 random 规划")),
        sleep_until=lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("不应进入 sleep_until")),
        set_schedule_cache=lambda payload: (_ for _ in ()).throw(AssertionError("不应写调度缓存")),
        logger=_Logger(),
    )

    plan = await planner.plan()

    assert plan.mode == "cron"
    assert plan.should_continue_loop is False
    assert plan.should_execute is False
    assert warnings and "cron 无效" in warnings[0][0]


@pytest.mark.asyncio
async def test_hdhive_lock_skips_random_execution_when_existing_lock_present() -> None:
    planner_module = _load_module(
        "core.services.hdhive_checkin_planner",
        hint="缺少 core.services.hdhive_checkin_planner，Task 15 planner owner 尚未拆出",
    )
    lock_module = _load_module(
        "core.services.hdhive_checkin_lock",
        hint="缺少 core.services.hdhive_checkin_lock，Task 15 lock owner 尚未拆出",
    )

    marked: list[datetime] = []
    infos: list[tuple[str, dict[str, object]]] = []

    class _Logger:
        def info(self, message: str, **kwargs) -> None:
            infos.append((message, kwargs))

        def warn(self, message: str, **kwargs) -> None:
            raise AssertionError(f"不应走 warn 分支: {message} {kwargs}")

    async def _try_write_lock(lock_key: str, payload: dict[str, object]) -> bool:
        assert lock_key.startswith("hdhive:checkin:runlock:")
        assert payload["mode"] == "random"
        return False

    async def _cache_get(lock_key: str) -> dict[str, object]:
        assert lock_key.startswith("hdhive:checkin:runlock:")
        return {"started_at": "2026-04-07T09:00:00", "mode": "random"}

    async def _on_random_skip(run_ts: datetime) -> None:
        marked.append(run_ts)

    owner = lock_module.HDHiveCheckinLock(
        try_write_lock=_try_write_lock,
        cache_get=_cache_get,
        on_random_skip=_on_random_skip,
        logger=_Logger(),
    )

    decision = await owner.acquire(
        plan=planner_module.HDHiveCheckinPlan(
            mode="random",
            should_continue_loop=True,
            should_execute=True,
        )
    )

    assert decision.should_execute is False
    assert len(marked) == 1
    assert infos and "今日已由其他实例执行" in infos[0][0]


@pytest.mark.asyncio
async def test_hdhive_lock_continues_when_existing_lock_read_fails() -> None:
    planner_module = _load_module(
        "core.services.hdhive_checkin_planner",
        hint="缺少 core.services.hdhive_checkin_planner，Task 15 planner owner 尚未拆出",
    )
    lock_module = _load_module(
        "core.services.hdhive_checkin_lock",
        hint="缺少 core.services.hdhive_checkin_lock，Task 15 lock owner 尚未拆出",
    )

    marked: list[datetime] = []
    warnings: list[tuple[str, dict[str, object]]] = []

    class _Logger:
        def info(self, message: str, **kwargs) -> None:
            raise AssertionError(f"不应走 info 分支: {message} {kwargs}")

        def warn(self, message: str, **kwargs) -> None:
            warnings.append((message, kwargs))

    async def _try_write_lock(_lock_key: str, _payload: dict[str, object]) -> bool:
        return False

    async def _cache_get(_lock_key: str) -> dict[str, object]:
        raise RuntimeError("kv read failed")

    async def _on_random_skip(run_ts: datetime) -> None:
        marked.append(run_ts)

    owner = lock_module.HDHiveCheckinLock(
        try_write_lock=_try_write_lock,
        cache_get=_cache_get,
        on_random_skip=_on_random_skip,
        logger=_Logger(),
    )

    decision = await owner.acquire(
        plan=planner_module.HDHiveCheckinPlan(
            mode="random",
            should_continue_loop=True,
            should_execute=True,
        )
    )

    assert decision.should_execute is True
    assert marked == []
    assert warnings and "无法读取现有锁" in warnings[0][0]


@pytest.mark.asyncio
async def test_hdhive_executor_skips_notify_for_clean_run_when_notify_always_disabled() -> None:
    planner_module = _load_module(
        "core.services.hdhive_checkin_planner",
        hint="缺少 core.services.hdhive_checkin_planner，Task 15 planner owner 尚未拆出",
    )
    executor_module = _load_module(
        "core.services.hdhive_checkin_executor",
        hint="缺少 core.services.hdhive_checkin_executor，Task 15 executor owner 尚未拆出",
    )

    marked: list[datetime] = []
    notified: list[str] = []

    async def _run_checkin(mode: str) -> list[dict[str, object]]:
        assert mode == "random"
        return [{"ok": True, "username": "dala"}]

    async def _mark_random_ran(run_ts: datetime) -> None:
        marked.append(run_ts)

    async def _apply_notify_policy(results: list[dict[str, object]]):
        assert results == [{"ok": True, "username": "dala"}]
        return 0, [], []

    def _build_notify_text(*args, **kwargs) -> str:
        raise AssertionError("notify_always=False 且无告警时不应构造通知文案")

    async def _notify(text: str) -> None:
        notified.append(text)

    owner = executor_module.HDHiveCheckinExecutor(
        run_checkin=_run_checkin,
        mark_random_ran=_mark_random_ran,
        apply_notify_policy=_apply_notify_policy,
        build_notify_text=_build_notify_text,
        notify=_notify,
        get_settings=lambda: type("Settings", (), {"HDHIVE_CHECKIN_NOTIFY_ALWAYS": False})(),
        logger=object(),
    )

    result = await owner.execute(
        plan=planner_module.HDHiveCheckinPlan(
            mode="random",
            should_continue_loop=True,
            should_execute=True,
        )
    )

    assert result.results == [{"ok": True, "username": "dala"}]
    assert len(marked) == 1
    assert notified == []
