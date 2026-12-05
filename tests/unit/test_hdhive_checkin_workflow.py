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
@pytest.mark.parametrize("stopped_during_backoff", [False, True])
async def test_hdhive_planner_invalid_cron_backs_off_instead_of_stopping(stopped_during_backoff: bool) -> None:
    # 无效 Cron 以前直接让签到服务停到下次重启；现在等 10 分钟再按最新配置重排，改对了就能恢复。
    planner_module = _load_module(
        "core.services.hdhive_checkin_planner",
        hint="缺少 core.services.hdhive_checkin_planner，Task 15 planner owner 尚未拆出",
    )

    class _StopEvent:
        def is_set(self) -> bool:
            return False

        async def wait(self) -> None:
            raise AssertionError("退避等待应走 _wait_backoff")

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
    waits: list[float] = []

    async def _fake_backoff(*, seconds: float) -> bool:
        waits.append(seconds)
        return stopped_during_backoff

    planner._wait_backoff = _fake_backoff

    plan = await planner.plan()

    assert plan.mode == "cron"
    assert plan.should_execute is False
    assert plan.should_continue_loop is (not stopped_during_backoff)
    assert waits == [600]
    assert warnings and "cron 无效" in warnings[0][0]
    assert warnings[0][1]["cron"] == "bad cron"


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


def test_hdhive_checkin_account_group_stays_info_when_recovered_warnings_exist(caplog, monkeypatch) -> None:
    runner_module = _load_module(
        "services.hdhive.checkin_runner",
        hint="缺少 services.hdhive.checkin_runner，无法验证 HDHive 自动签到日志汇总",
    )
    feature_module = _load_module(
        "tg_bot.features.hdhive.checkin",
        hint="缺少 tg_bot.features.hdhive.checkin，无法验证 HDHive 自动签到日志汇总",
    )

    account = feature_module.HDHiveAccount(username="dala", password="pw", remark="主号")
    monkeypatch.setattr(feature_module, "_parse_accounts_from_settings", lambda: [account])
    monkeypatch.setattr(feature_module, "_record_last_checkin", lambda _username, _result: "2026-06-28T14:30:00")

    def _checkin_account(*, username: str, password: str):
        assert (username, password) == ("dala", "pw")
        feature_module.biz.warn("⚠️ HDHive 登录预热失败：后续已自动恢复。")
        return {"ok": True, "kind": "already", "message": "already_checked_in"}

    monkeypatch.setattr(feature_module, "checkin_account", _checkin_account)

    caplog.set_level("INFO")
    result = runner_module.checkin_all_accounts()

    assert result[0]["ok"] is True
    finish_records = [r for r in caplog.records if "HDHive 自动签到" in r.getMessage() and "完成" in r.getMessage()]
    assert finish_records, "应输出 HDHive 自动签到完成汇总"
    assert all(r.levelname != "WARNING" for r in finish_records)
    assert any("✅ 完成（含跳过） HDHive 自动签到" in r.getMessage() for r in finish_records)
    assert not any("⚠️ 完成（含跳过） HDHive 自动签到" in r.getMessage() for r in finish_records)


@pytest.mark.asyncio
async def test_hdhive_scheduled_group_stays_info_when_checkin_recovers_from_warnings(caplog, monkeypatch) -> None:
    service_module = _load_module(
        "core.services.hdhive_checkin",
        hint="缺少 core.services.hdhive_checkin，无法验证 HDHive 定时签到日志汇总",
    )
    runner_module = _load_module(
        "services.hdhive.checkin_runner",
        hint="缺少 services.hdhive.checkin_runner，无法验证 HDHive 定时签到日志汇总",
    )

    def _checkin_all_accounts():
        service_module.biz.warn("⚠️ HDHive 登录未获取到 token：后续已换指纹成功。")
        return [{"ok": True, "kind": "already", "username": "dala"}]

    monkeypatch.setattr(runner_module, "checkin_all_accounts", _checkin_all_accounts)

    caplog.set_level("INFO")
    results = await service_module._run_hdhive_checkin_in_thread("random")

    assert results == [{"ok": True, "kind": "already", "username": "dala"}]
    finish_records = [r for r in caplog.records if "HDHive 自动签到(定时)" in r.getMessage() and "完成" in r.getMessage()]
    assert finish_records, "应输出 HDHive 定时签到完成汇总"
    assert all(r.levelname != "WARNING" for r in finish_records)
    assert any("✅ 完成（含跳过） HDHive 自动签到(定时)" in r.getMessage() for r in finish_records)
    assert not any("⚠️ 完成（含跳过） HDHive 自动签到(定时)" in r.getMessage() for r in finish_records)


@pytest.mark.asyncio
async def test_scheduled_checkin_notice_only_mentions_tg_chat_id_when_a_bot_is_set_up(monkeypatch) -> None:
    from core.services import hdhive_checkin as service_module
    from settings.runtime import reload_settings

    warned: list[str] = []
    sent: list[dict[str, object]] = []

    class _Telegram:
        async def call_json(self, method: str, *, params: dict[str, object]) -> dict[str, object]:
            sent.append({"method": method, **params})
            return {"ok": True}

    monkeypatch.setattr(service_module.biz, "warn_once", lambda msg, *args, **kw: warned.append(str(msg)))
    monkeypatch.delenv("TG_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TG_CHAT_ID", raising=False)
    reload_settings()

    # 没配机器人：本来就不发，不提示 TG_CHAT_ID
    await service_module._notify_scheduled_checkin(_Telegram(), "签到汇总")
    assert warned == [] and sent == []

    monkeypatch.setenv("TG_BOT_TOKEN", "123:abc")
    reload_settings()
    await service_module._notify_scheduled_checkin(_Telegram(), "签到汇总")
    assert any("TG_CHAT_ID" in msg for msg in warned) and sent == []

    monkeypatch.setenv("TG_CHAT_ID", "-1001,-1002")
    reload_settings()
    await service_module._notify_scheduled_checkin(_Telegram(), "签到汇总")
    assert [(m["method"], m["chat_id"], m["text"]) for m in sent] == [("sendMessage", -1001, "签到汇总"), ("sendMessage", -1002, "签到汇总")]
