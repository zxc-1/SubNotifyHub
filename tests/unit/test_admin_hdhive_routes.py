from __future__ import annotations

from fastapi import Request
from fastapi.testclient import TestClient

from core.bootstrap import create_app


def test_admin_hdhive_checkin_all_returns_error_payload_on_runner_exception(monkeypatch) -> None:
    import admin.routes_hdhive as routes_hdhive
    import tg_bot.features.hdhive.checkin as checkin_module

    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    def _boom() -> list[dict[str, object]]:
        raise RuntimeError("runner failed")

    app.dependency_overrides[routes_hdhive.get_admin_user] = _admin_user
    monkeypatch.setattr(checkin_module, "checkin_all_accounts", _boom)

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post("/admin/api/hdhive/checkin/run", json={"scope": "all"})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["success"] is False
    assert body["error"]["code"] == "HTTP_ERROR"
    assert "签到异常：RuntimeError" in body["error"]["message"]


def test_admin_hdhive_checkin_rejects_malformed_json_without_running_all(monkeypatch) -> None:
    import admin.routes_hdhive as routes_hdhive
    import tg_bot.features.hdhive.checkin as checkin_module

    app = create_app()
    calls: list[str] = []

    def _admin_user(_request: Request) -> str:
        return "admin"

    def _all_accounts() -> list[dict[str, object]]:
        calls.append("all")
        return []

    app.dependency_overrides[routes_hdhive.get_admin_user] = _admin_user
    monkeypatch.setattr(checkin_module, "checkin_all_accounts", _all_accounts)

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post(
            "/admin/api/hdhive/checkin/run",
            content="{",
            headers={"content-type": "application/json"},
        )

    assert response.status_code == 400, response.text
    assert calls == []


def test_admin_hdhive_checkin_rejects_whitespace_json_body_without_running_all(monkeypatch) -> None:
    import admin.routes_hdhive as routes_hdhive
    import tg_bot.features.hdhive.checkin as checkin_module

    app = create_app()
    calls: list[str] = []

    def _admin_user(_request: Request) -> str:
        return "admin"

    def _all_accounts() -> list[dict[str, object]]:
        calls.append("all")
        return []

    app.dependency_overrides[routes_hdhive.get_admin_user] = _admin_user
    monkeypatch.setattr(checkin_module, "checkin_all_accounts", _all_accounts)

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post(
            "/admin/api/hdhive/checkin/run",
            content="   ",
            headers={"content-type": "application/json"},
        )

    assert response.status_code == 400, response.text
    assert calls == []


def _checkin_app(monkeypatch, *, run_all):
    import admin.routes_hdhive as routes_hdhive
    import tg_bot.features.hdhive.checkin as checkin_module

    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    async def _no_notify(_results) -> None:
        return None

    app.dependency_overrides[routes_hdhive.get_admin_user] = _admin_user
    monkeypatch.setattr(checkin_module, "checkin_all_accounts", run_all)
    # TG 通知是外部副作用，这里不发。
    monkeypatch.setattr(routes_hdhive, "_notify_manual_checkin_results", _no_notify)
    return app


def test_admin_hdhive_checkin_rejects_second_run_while_first_is_running(monkeypatch) -> None:
    # 一次签到要逐个账号登录，可能跑好几分钟；期间再点（或前端超时后重试）不能再起一轮。
    import threading

    started = threading.Event()
    release = threading.Event()
    runs: list[str] = []

    def _slow_all() -> list[dict[str, object]]:
        runs.append("all")
        started.set()
        assert release.wait(timeout=10), "测试没有放行第一次签到"
        return [{"ok": True, "kind": "success", "username": "alice"}]

    app = _checkin_app(monkeypatch, run_all=_slow_all)
    first: dict[str, object] = {}

    with TestClient(app, raise_server_exceptions=False) as client:

        def _first_request() -> None:
            first["response"] = client.post("/admin/api/hdhive/checkin/run", json={"scope": "all"})

        worker = threading.Thread(target=_first_request)
        worker.start()
        try:
            assert started.wait(timeout=10), "第一次签到没有开始"
            busy = client.post("/admin/api/hdhive/checkin/run", json={"scope": "all"})
        finally:
            release.set()
            worker.join(timeout=10)
        after = client.post("/admin/api/hdhive/checkin/run", json={"scope": "all"})

    assert busy.status_code == 409, busy.text
    assert "签到正在进行" in busy.text
    assert first["response"].status_code == 200, first["response"].text
    # 第一轮结束后锁要释放，下一次照常执行。
    assert after.status_code == 200, after.text
    assert runs == ["all", "all"]


def test_admin_hdhive_checkin_releases_lock_after_runner_exception(monkeypatch) -> None:
    calls: list[str] = []

    def _flaky_all() -> list[dict[str, object]]:
        calls.append("all")
        if len(calls) == 1:
            raise RuntimeError("runner failed")
        return []

    app = _checkin_app(monkeypatch, run_all=_flaky_all)

    with TestClient(app, raise_server_exceptions=False) as client:
        failed = client.post("/admin/api/hdhive/checkin/run", json={"scope": "all"})
        retried = client.post("/admin/api/hdhive/checkin/run", json={"scope": "all"})

    assert "签到异常：RuntimeError" in failed.text
    assert retried.status_code == 200, retried.text
    assert calls == ["all", "all"]
