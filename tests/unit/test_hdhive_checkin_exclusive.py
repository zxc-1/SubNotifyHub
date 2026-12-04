"""HDHive 手动签到和定时签到共用一把进程内的锁（services/hdhive/checkin_runner.py）。"""

from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace

import pytest

from services.hdhive import checkin_runner


def _hold_lock(started: threading.Event, release: threading.Event) -> threading.Thread:
    """在另一个线程里占住签到锁，直到测试放行。"""

    def _running_checkin() -> list[dict[str, object]]:
        started.set()
        assert release.wait(timeout=10), "测试没有放行占锁的签到"
        return []

    worker = threading.Thread(target=checkin_runner.run_checkin_exclusive, args=(_running_checkin,), kwargs={"wait": False})
    worker.start()
    assert started.wait(timeout=10), "占锁的签到没有开始"
    return worker


def test_run_without_waiting_is_rejected_while_another_checkin_runs() -> None:
    started, release = threading.Event(), threading.Event()
    worker = _hold_lock(started, release)
    calls: list[str] = []
    try:
        assert checkin_runner.checkin_lock_held() is True
        with pytest.raises(checkin_runner.CheckinBusyError):
            checkin_runner.run_checkin_exclusive(lambda: calls.append("second") or [], wait=False)
    finally:
        release.set()
        worker.join(timeout=10)

    assert calls == []
    assert checkin_runner.checkin_lock_held() is False


def test_waiting_run_starts_after_the_running_checkin_finishes() -> None:
    started, release = threading.Event(), threading.Event()
    worker = _hold_lock(started, release)
    order: list[str] = []
    waited: list[str] = []
    outcome: dict[str, object] = {}

    def _scheduled() -> list[dict[str, object]]:
        order.append("scheduled")
        return [{"ok": True}]

    def _wait_then_run() -> None:
        outcome["results"] = checkin_runner.run_checkin_exclusive(_scheduled, wait=True, on_wait=lambda: waited.append("waiting"))

    waiter = threading.Thread(target=_wait_then_run)
    waiter.start()
    try:
        waiter.join(timeout=0.3)
        # 占锁的那一轮还没结束：等待方既不跳过也不并发
        assert waiter.is_alive()
        assert order == []
    finally:
        release.set()
        worker.join(timeout=10)
        waiter.join(timeout=10)

    assert order == ["scheduled"]
    assert outcome["results"] == [{"ok": True}]
    assert waited == ["waiting"]


def test_lock_holder_says_who_is_running_the_checkin() -> None:
    # 接口据此告诉用户占着锁的是定时签到还是另一次手动签到
    seen: list[str] = []

    checkin_runner.run_checkin_exclusive(lambda: seen.append(checkin_runner.checkin_lock_holder()), wait=False, holder=checkin_runner.HOLDER_MANUAL)

    assert seen == [checkin_runner.HOLDER_MANUAL]
    assert checkin_runner.checkin_lock_holder() == ""


def test_lock_is_released_after_the_checkin_raises() -> None:
    def _boom() -> list[dict[str, object]]:
        raise RuntimeError("runner failed")

    with pytest.raises(RuntimeError):
        checkin_runner.run_checkin_exclusive(_boom, wait=False)

    assert checkin_runner.checkin_lock_held() is False
    assert checkin_runner.run_checkin_exclusive(lambda: [{"ok": True}], wait=False) == [{"ok": True}]


def test_checkin_all_accounts_reports_each_finished_account(monkeypatch) -> None:
    from tg_bot.features.hdhive import checkin as feature_checkin

    accounts = [
        feature_checkin.HDHiveAccount(username="alice", password="pw-a", remark="主号"),
        feature_checkin.HDHiveAccount(username="bob", password="pw-b", remark=""),
    ]
    monkeypatch.setattr(feature_checkin, "_parse_accounts_from_settings", lambda: accounts)
    monkeypatch.setattr(feature_checkin, "_record_last_checkin", lambda _username, _result: "2026-10-30T09:00:00")
    monkeypatch.setattr(feature_checkin, "checkin_account", lambda *, username, password: {"ok": True, "kind": "success", "message": "ok"})
    # 账号之间固定间隔 1.2 秒，测试里不真等
    monkeypatch.setattr(checkin_runner, "time", SimpleNamespace(sleep=lambda _seconds: None))
    reported: list[tuple[list[dict[str, object]], int]] = []

    results = checkin_runner.checkin_all_accounts(on_result=lambda done, total: reported.append((done, total)))

    assert [r["username"] for r in results] == ["alice", "bob"]
    # 开始时先报总数；之后每签完一个账号报一次，报出去的是带用户名和备注的快照
    assert [([(r["username"], r["remark"]) for r in done], total) for done, total in reported] == [
        ([], 2),
        ([("alice", "主号")], 2),
        ([("alice", "主号"), ("bob", "")], 2),
    ]


@pytest.mark.asyncio
async def test_scheduled_checkin_waits_for_a_running_manual_checkin(caplog, monkeypatch) -> None:
    from core.services import hdhive_checkin as service_module

    order: list[str] = []

    def _scheduled_all() -> list[dict[str, object]]:
        order.append(f"scheduled:{checkin_runner.checkin_lock_holder()}")
        return [{"ok": True, "kind": "success", "username": "dala"}]

    monkeypatch.setattr(checkin_runner, "checkin_all_accounts", _scheduled_all)
    caplog.set_level("INFO")
    started, release = threading.Event(), threading.Event()
    worker = _hold_lock(started, release)
    try:
        task = asyncio.create_task(service_module._run_hdhive_checkin_in_thread("random"))
        await asyncio.sleep(0.3)
        # 手动这一轮还没结束：定时签到在等，不跳过也不并发
        assert not task.done()
        assert order == []
    finally:
        release.set()
        worker.join(timeout=10)
    results = await asyncio.wait_for(task, timeout=10)

    # 定时签到拿锁时记下自己是谁：手动签到被拒时能说清是在等定时签到
    assert order == [f"scheduled:{checkin_runner.HOLDER_SCHEDULED}"]
    assert results == [{"ok": True, "kind": "success", "username": "dala"}]
    assert any("手动签到还没结束" in r.getMessage() for r in caplog.records)
