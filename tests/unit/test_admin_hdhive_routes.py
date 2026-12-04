"""Admin routes: HDHive 手动签到（admin/routes_hdhive.py）。

「全部签到」是后台任务：POST 返回 202 和任务状态，GET /admin/api/hdhive/checkin/job 查进度。
单账号签到仍然同步返回结果。手动签到和定时签到共用 services/hdhive/checkin_runner.py 的锁。
"""

from __future__ import annotations

import threading
import time

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from core.bootstrap import create_app
from core.runtime_env import get_env_path

RUN_URL = "/admin/api/hdhive/checkin/run"
JOB_URL = "/admin/api/hdhive/checkin/job"


def _checkin_app(monkeypatch, *, run_all=None, notify=None):
    import admin.routes_hdhive as routes_hdhive
    import tg_bot.features.hdhive.checkin as checkin_module

    # 任务状态落在 KV（SQLite）里：每个测试用自己的库；同一个测试里再建的 app（模拟重启）读同一个库
    monkeypatch.setenv("TG_BOT_DB_PATH", str(get_env_path().parent / "tg_bot.db"))
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    async def _no_notify(_results) -> None:
        return None

    app.dependency_overrides[routes_hdhive.get_admin_user] = _admin_user
    if run_all is not None:
        monkeypatch.setattr(checkin_module, "checkin_all_accounts", run_all)
    # TG 通知是外部副作用，这里不发。
    monkeypatch.setattr(routes_hdhive, "_notify_manual_checkin_results", notify or _no_notify)
    return app


def _wait_job_status(client: TestClient, wanted) -> dict:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        response = client.get(JOB_URL)
        assert response.status_code == 200, response.text
        job = response.json()["data"]["job"]
        if job and wanted(job["status"]):
            return job
        time.sleep(0.02)
    raise AssertionError("后台签到任务 10 秒内没有到预期状态")


def _wait_job_finished(client: TestClient) -> dict:
    return _wait_job_status(client, lambda status: status not in ("running", "waiting"))


def _hold_shared_lock(started: threading.Event, release: threading.Event) -> threading.Thread:
    """模拟一轮正在跑的定时签到：在另一个线程里占住共用锁。"""
    from services.hdhive import checkin_runner

    def _scheduled_checkin() -> list[dict[str, object]]:
        started.set()
        assert release.wait(timeout=10), "测试没有放行定时签到"
        return []

    worker = threading.Thread(
        target=checkin_runner.run_checkin_exclusive, args=(_scheduled_checkin,), kwargs={"wait": True, "holder": checkin_runner.HOLDER_SCHEDULED}
    )
    worker.start()
    assert started.wait(timeout=10), "定时签到没有开始"
    return worker


def test_admin_hdhive_checkin_all_records_runner_exception_in_job(monkeypatch) -> None:
    def _boom(*, on_result=None) -> list[dict[str, object]]:
        raise RuntimeError("runner failed")

    app = _checkin_app(monkeypatch, run_all=_boom)

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post(RUN_URL, json={"scope": "all"})
        job = _wait_job_finished(client)

    assert response.status_code == 202, response.text
    assert job["status"] == "failed"
    assert "签到异常：RuntimeError" in job["detail"]


def test_admin_hdhive_checkin_rejects_malformed_json_without_running_all(monkeypatch) -> None:
    calls: list[str] = []

    def _all_accounts(*, on_result=None) -> list[dict[str, object]]:
        calls.append("all")
        return []

    app = _checkin_app(monkeypatch, run_all=_all_accounts)

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post(RUN_URL, content="{", headers={"content-type": "application/json"})

    assert response.status_code == 400, response.text
    assert calls == []


def test_admin_hdhive_checkin_rejects_whitespace_json_body_without_running_all(monkeypatch) -> None:
    calls: list[str] = []

    def _all_accounts(*, on_result=None) -> list[dict[str, object]]:
        calls.append("all")
        return []

    app = _checkin_app(monkeypatch, run_all=_all_accounts)

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post(RUN_URL, content="   ", headers={"content-type": "application/json"})

    assert response.status_code == 400, response.text
    assert calls == []


def test_admin_hdhive_checkin_job_is_null_before_any_run(monkeypatch) -> None:
    app = _checkin_app(monkeypatch)

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get(JOB_URL)

    assert response.status_code == 200, response.text
    assert response.json()["data"] == {"job": None}


def test_admin_hdhive_checkin_rejects_second_run_while_first_is_running(monkeypatch) -> None:
    # 一次签到要逐个账号登录，可能跑好几分钟；期间再点「全部签到」或单账号签到都不能再起一轮。
    started = threading.Event()
    release = threading.Event()
    runs: list[str] = []

    def _slow_all(*, on_result=None) -> list[dict[str, object]]:
        runs.append("all")
        started.set()
        assert release.wait(timeout=10), "测试没有放行第一次签到"
        return [{"ok": True, "kind": "success", "username": "alice"}]

    app = _checkin_app(monkeypatch, run_all=_slow_all)

    with TestClient(app, raise_server_exceptions=False) as client:
        try:
            first = client.post(RUN_URL, json={"scope": "all"})
            assert started.wait(timeout=10), "第一次签到没有开始"
            busy_all = client.post(RUN_URL, json={"scope": "all"})
            busy_one = client.post(RUN_URL, json={"username": "alice"})
        finally:
            release.set()
        first_job = _wait_job_finished(client)
        after = client.post(RUN_URL, json={"scope": "all"})
        after_job = _wait_job_finished(client)

    assert first.status_code == 202, first.text
    assert busy_all.status_code == 409, busy_all.text
    assert "签到正在进行" in busy_all.text
    assert busy_one.status_code == 409, busy_one.text
    assert first_job["status"] == "done"
    # 第一轮结束后锁要释放，下一次照常执行。
    assert after.status_code == 202, after.text
    assert after_job["id"] != first_job["id"]
    assert after_job["status"] == "done"
    assert runs == ["all", "all"]


def test_admin_hdhive_checkin_releases_lock_after_runner_exception(monkeypatch) -> None:
    calls: list[str] = []

    def _flaky_all(*, on_result=None) -> list[dict[str, object]]:
        calls.append("all")
        if len(calls) == 1:
            raise RuntimeError("runner failed")
        return []

    app = _checkin_app(monkeypatch, run_all=_flaky_all)

    with TestClient(app, raise_server_exceptions=False) as client:
        client.post(RUN_URL, json={"scope": "all"})
        failed = _wait_job_finished(client)
        retried = client.post(RUN_URL, json={"scope": "all"})
        retried_job = _wait_job_finished(client)

    assert failed["status"] == "failed"
    assert "签到异常：RuntimeError" in failed["detail"]
    assert retried.status_code == 202, retried.text
    assert retried_job["status"] == "done"
    assert calls == ["all", "all"]


def test_admin_hdhive_checkin_all_job_reports_progress_and_notifies_once(monkeypatch) -> None:
    first_done = threading.Event()
    release = threading.Event()
    notified: list[list[str]] = []

    def _two_accounts(*, on_result=None) -> list[dict[str, object]]:
        alice = {"ok": True, "kind": "success", "username": "alice", "remark": "主号"}
        bob = {"ok": False, "kind": "failed", "username": "bob", "remark": "", "message": "login_failed"}
        on_result([], 2)
        on_result([alice], 2)
        first_done.set()
        assert release.wait(timeout=10), "测试没有放行第二个账号"
        on_result([alice, bob], 2)
        return [alice, bob]

    async def _capture_notify(results) -> None:
        notified.append([str(r.get("username")) for r in results])

    app = _checkin_app(monkeypatch, run_all=_two_accounts, notify=_capture_notify)

    with TestClient(app, raise_server_exceptions=False) as client:
        try:
            started = client.post(RUN_URL, json={"scope": "all"})
            assert started.status_code == 202, started.text
            assert first_done.wait(timeout=10), "第一个账号没有签完"
            partial = client.get(JOB_URL).json()["data"]["job"]
        finally:
            release.set()
        finished = _wait_job_finished(client)

    job = started.json()["data"]["job"]
    assert job["status"] == "running"
    assert job["id"] == finished["id"]
    assert partial["status"] == "running"
    assert (partial["done"], partial["total"]) == (1, 2)
    assert [r["username"] for r in partial["results"]] == ["alice"]
    assert finished["status"] == "done"
    assert (finished["done"], finished["total"]) == (2, 2)
    assert [r["username"] for r in finished["results"]] == ["alice", "bob"]
    assert finished["finished_at"]
    # TG 汇总通知整轮只发一次，不按账号发
    assert notified == [["alice", "bob"]]


def test_admin_hdhive_manual_checkin_rejected_while_scheduled_checkin_runs(monkeypatch) -> None:
    runs: list[str] = []

    def _all_accounts(*, on_result=None) -> list[dict[str, object]]:
        runs.append("all")
        return []

    app = _checkin_app(monkeypatch, run_all=_all_accounts)
    started, release = threading.Event(), threading.Event()

    with TestClient(app, raise_server_exceptions=False) as client:
        worker = _hold_shared_lock(started, release)
        try:
            busy_all = client.post(RUN_URL, json={"scope": "all"})
            busy_one = client.post(RUN_URL, json={"username": "alice"})
            job = client.get(JOB_URL)
        finally:
            release.set()
            worker.join(timeout=10)

    assert busy_all.status_code == 409, busy_all.text
    # 说清楚占着的是定时签到，用户知道等它跑完就行
    assert "定时签到正在进行" in busy_all.text
    assert busy_one.status_code == 409, busy_one.text
    # 被拒绝时不建任务，也不签到
    assert job.json()["data"] == {"job": None}
    assert runs == []


def test_admin_hdhive_checkin_waits_when_scheduled_checkin_wins_the_lock(monkeypatch) -> None:
    # 接口先查锁再起线程；定时签到恰好在这中间拿到锁时，手动这一轮等它跑完再签，不记成失败，也不并发。
    import services.hdhive.checkin_runner as checkin_runner
    import tg_bot.features.hdhive.checkin as checkin_module

    runs: list[str] = []

    def _all_accounts(*, on_result=None) -> list[dict[str, object]]:
        runs.append("all")
        return []

    def _checkin_account(*, username: str, password: str) -> dict[str, object]:
        runs.append(username)
        return {"ok": True, "kind": "success"}

    app = _checkin_app(monkeypatch, run_all=_all_accounts)
    monkeypatch.setattr(checkin_runner, "checkin_lock_held", lambda: False)
    monkeypatch.setattr(checkin_module, "_parse_accounts_from_settings", lambda: [checkin_module.HDHiveAccount(username="alice", password="pw")])
    monkeypatch.setattr(checkin_module, "checkin_account", _checkin_account)
    started, release = threading.Event(), threading.Event()

    with TestClient(app, raise_server_exceptions=False) as client:
        worker = _hold_shared_lock(started, release)
        try:
            response = client.post(RUN_URL, json={"scope": "all"})
            waiting = _wait_job_status(client, lambda status: status != "running")
            single = client.post(RUN_URL, json={"username": "alice"})
            again = client.post(RUN_URL, json={"scope": "all"})
            runs_while_waiting = list(runs)
        finally:
            release.set()
            worker.join(timeout=10)
        job = _wait_job_finished(client)

    assert response.status_code == 202, response.text
    assert waiting["status"] == "waiting"
    # 等着的时候不签；单账号签到、再点一次全部签到都照样拒绝，不会排上第二轮
    assert runs_while_waiting == []
    assert single.status_code == 409, single.text
    assert again.status_code == 409, again.text
    assert job["status"] == "done"
    assert runs == ["all"]


def test_admin_hdhive_checkin_job_survives_a_restart_as_interrupted(monkeypatch) -> None:
    # 签到跑到一半服务重启：重启后查任务要能看出这一轮被中断了、签到了哪一步，不能直接查不到
    first_done, release = threading.Event(), threading.Event()
    alice = {"ok": True, "kind": "success", "username": "alice", "remark": "主号"}

    def _two_accounts(*, on_result=None) -> list[dict[str, object]]:
        on_result([], 2)
        on_result([alice], 2)
        first_done.set()
        assert release.wait(timeout=10), "测试没有放行第二个账号"
        return [alice]

    app = _checkin_app(monkeypatch, run_all=_two_accounts)

    with TestClient(app, raise_server_exceptions=False) as client:
        try:
            started = client.post(RUN_URL, json={"scope": "all"})
            assert first_done.wait(timeout=10), "第一个账号没有签完"
            # 重启后的新进程：内存里没有这一轮，只剩落盘的状态
            restarted = TestClient(_checkin_app(monkeypatch), raise_server_exceptions=False)
            after_restart = restarted.get(JOB_URL).json()["data"]["job"]
        finally:
            release.set()
        _wait_job_finished(client)

    assert after_restart["id"] == started.json()["data"]["job"]["id"]
    assert after_restart["status"] == "interrupted"
    assert (after_restart["done"], after_restart["total"]) == (1, 2)
    assert [r["username"] for r in after_restart["results"]] == ["alice"]
    assert "重启" in after_restart["detail"] and "1/2" in after_restart["detail"]


def test_admin_hdhive_finished_checkin_job_is_still_reported_after_a_restart(monkeypatch) -> None:
    def _one_account(*, on_result=None) -> list[dict[str, object]]:
        alice = {"ok": True, "kind": "success", "username": "alice", "remark": ""}
        on_result([alice], 1)
        return [alice]

    app = _checkin_app(monkeypatch, run_all=_one_account)
    with TestClient(app, raise_server_exceptions=False) as client:
        client.post(RUN_URL, json={"scope": "all"})
        finished = _wait_job_finished(client)

    after_restart = TestClient(_checkin_app(monkeypatch), raise_server_exceptions=False).get(JOB_URL).json()["data"]["job"]

    assert finished["status"] == "done"
    # 已经结束的那一轮原样返回，不当成中断
    assert after_restart == finished


def test_a_finished_checkin_job_ignores_late_progress_from_the_worker_thread(monkeypatch) -> None:
    # 服务停止时按「被中断」收尾后，签到线程还会跑完剩下的账号：这时的进度不能把状态改回进行中
    import admin.routes_hdhive as routes_hdhive

    saved: list[dict] = []
    monkeypatch.setattr(routes_hdhive, "_save_job_record", saved.append)
    job = routes_hdhive._CheckinJob()

    job.finish(None, detail="签到被中断（服务正在停止）", persist=False)
    job.progress([{"username": "alice", "ok": True}], 2)
    job.mark_running()
    job.finish([{"username": "alice", "ok": True}], detail="")

    snap = job.snapshot()
    assert (snap["status"], snap["detail"], snap["results"]) == ("failed", "签到被中断（服务正在停止）", [])
    # KV 里留着停止前的「进行中」，重启后按被中断报
    assert saved == []


@pytest.mark.asyncio
async def test_manual_checkin_notice_is_silent_when_telegram_is_not_set_up(monkeypatch) -> None:
    import admin.routes_hdhive as routes_hdhive
    from settings.runtime import reload_settings

    warned: list[str] = []
    monkeypatch.setattr(routes_hdhive.logger, "warn_once", lambda msg, **kw: warned.append(msg))
    monkeypatch.delenv("TG_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TG_CHAT_ID", raising=False)
    reload_settings()

    # 没配机器人：本来就不发 TG 通知，不该提示 TG_CHAT_ID 没配
    await routes_hdhive._notify_manual_checkin("签到汇总")
    assert warned == []

    monkeypatch.setenv("TG_BOT_TOKEN", "123:abc")
    reload_settings()
    await routes_hdhive._notify_manual_checkin("签到汇总")
    assert any("TG_CHAT_ID" in msg for msg in warned)


def test_admin_hdhive_single_checkin_holds_the_shared_lock(monkeypatch) -> None:
    # 单账号签到也占共用锁：定时签到会等它结束，不会同时登录同一个账号。
    import admin.routes_hdhive as routes_hdhive
    import services.hdhive.checkin_runner as checkin_runner
    import tg_bot.features.hdhive.checkin as checkin_module

    held: list[bool] = []

    def _checkin_account(*, username: str, password: str) -> dict[str, object]:
        held.append(checkin_runner.checkin_lock_held())
        return {"ok": True, "kind": "success", "message": "ok"}

    async def _skip_cache(_username, _result, *, user) -> None:
        return None

    app = _checkin_app(monkeypatch)
    monkeypatch.setattr(checkin_module, "_parse_accounts_from_settings", lambda: [checkin_module.HDHiveAccount(username="alice", password="pw")])
    monkeypatch.setattr(checkin_module, "checkin_account", _checkin_account)
    monkeypatch.setattr(routes_hdhive, "_cache_single_checkin_result", _skip_cache)

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post(RUN_URL, json={"username": "alice"})

    assert response.status_code == 200, response.text
    assert [r["username"] for r in response.json()["data"]["results"]] == ["alice"]
    assert held == [True]
    assert checkin_runner.checkin_lock_held() is False
