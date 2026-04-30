"""PR1/PR2/PR3 关键链路冒烟/回归单测（按 文本.txt 的 Step2 方案）。

目标：
- 覆盖 Plans(采集计划) / Runs(执行记录) / Subscriptions(订阅规则+扫描入口) / Tasks(投递任务)
  的核心 API 链路，防止出现“导入写错/缺方法/接口 500”的低级错误。
- 不依赖真实 SQLite / 外部网络：通过 monkeypatch 替换 store/runtime 层。
- 失败不静默：若 pool 不就绪，必须返回 503 + detail.hint（而不是 500）。

注：这些测试关注“链路不崩 + 返回结构稳定”，并不替代更深的 store/DB 集成测试。
"""

from __future__ import annotations

import sqlite3
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException, Request
from fastapi.testclient import TestClient

from admin.routes_base import get_admin_user
from core.bootstrap import create_app


@pytest.fixture()
def client(monkeypatch):
    app = create_app()

    # Bypass admin auth for API tests
    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def unauthenticated_client():
    app = create_app()
    with TestClient(app) as c:
        yield c


def _unwrap_success(obj: Any) -> Any:
    """Unwrap PR1 response envelope.

    - Before PR1: routes returned {ok, data, ...}
    - After  PR1: middleware wraps into {success, data, error, trace_id, timestamp}
    """

    if isinstance(obj, dict) and "success" in obj:
        assert obj.get("success") is True, obj
        return obj.get("data")
    return obj


def _patch_get_pool_ok(monkeypatch):
    import services.crawler.usecases as uc

    async def _fake_get_pool(_request):
        return object()

    monkeypatch.setattr(uc, "_get_pool", _fake_get_pool)


def _patch_get_pool_503(monkeypatch):
    import services.crawler.usecases as uc

    async def _fake_get_pool(_request):
        raise HTTPException(status_code=503, detail={"error": "crawler DB pool not ready", "hint": {"tip": "check db path"}})

    monkeypatch.setattr(uc, "_get_pool", _fake_get_pool)


def _patch_public_runtime_boundary(
    monkeypatch,
    *,
    read_overrides=lambda: {},
    write_overrides=lambda _data: None,
):
    import services.crawler.usecases as uc
    from services.crawler import admin_runtime_snapshot as crawler_admin_runtime_snapshot

    monkeypatch.setattr(
        uc,
        "overrides_store",
        lambda: SimpleNamespace(
            read=read_overrides,
            write=write_overrides,
            deep_merge=crawler_admin_runtime_snapshot.deep_merge,
            sanitize_ui_config_tree=crawler_admin_runtime_snapshot.sanitize_ui_config_tree,
            default_config_from_env=crawler_admin_runtime_snapshot.default_config_from_env,
            build_ui_config=crawler_admin_runtime_snapshot.build_ui_config,
        ),
    )


def test_subscription_scan_routes_require_admin_login(unauthenticated_client: TestClient):
    checks = [
        ("GET", "/admin/crawler/subscriptions/scan_status"),
        ("POST", "/admin/crawler/subscriptions/scan_now"),
        ("POST", "/admin/crawler/subscriptions/s1/run_now"),
        ("GET", "/admin/crawler/subscription_scans"),
        ("GET", "/admin/crawler/subscription_scans/scan1"),
        ("GET", "/admin/crawler/subscription_scans/scan1/tasks"),
    ]
    for method, path in checks:
        response = unauthenticated_client.request(method, path)
        assert response.status_code == 401, path


@pytest.mark.asyncio
async def test_usecase_status_query_run_delegate_via_admin_service_factory(monkeypatch: pytest.MonkeyPatch) -> None:
    import services.crawler.item_handlers as item_handlers
    import services.crawler.run_handlers as run_handlers
    import services.crawler.usecases as uc

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    admin_usecase = uc.CrawlerAdminUsecase(request)
    status_marker = {"ok": True, "data": {"delegated": "status"}}
    meta_marker = {"ok": True, "data": {"delegated": "meta"}}
    run_marker = {"ok": True, "data": {"delegated": "run_once"}}
    stub_query_service = object()
    stub_run_service = object()
    seen: dict[str, Any] = {}

    class StubStatusService:
        async def status(self) -> dict[str, Any]:
            seen["status_service_used"] = True
            return status_marker

    class StubFactory:
        def status_service(self) -> StubStatusService:
            seen["status_factory_used"] = True
            return StubStatusService()

        def query_service(self) -> object:
            seen["query_factory_used"] = True
            return stub_query_service

        def run_service(self) -> object:
            seen["run_factory_used"] = True
            return stub_run_service

    async def _meta(*, query_service: Any, **_kwargs: Any) -> dict[str, Any]:
        seen["query_service"] = query_service
        return meta_marker

    async def _run_once(*, run_service: Any) -> dict[str, Any]:
        seen["run_service"] = run_service
        return run_marker

    monkeypatch.setattr(uc.CrawlerAdminUsecase, "_service_factory", lambda self: StubFactory())
    monkeypatch.setattr(item_handlers, "meta", _meta)
    monkeypatch.setattr(run_handlers, "run_once", _run_once)

    assert await admin_usecase.status() is status_marker
    assert await admin_usecase.meta() is meta_marker
    assert await admin_usecase.run_once() is run_marker
    assert seen["status_service_used"] is True
    assert seen["query_service"] is stub_query_service
    assert seen["run_service"] is stub_run_service


def test_plans_crud_apply_and_run_once_chain(client: TestClient, monkeypatch):
    _patch_get_pool_ok(monkeypatch)

    # --- list plans (ensure default plan + list) ---
    import crawler.plans.store as plan_store

    calls: dict[str, Any] = {"ensure_default_plan": 0, "write_overrides": None}

    def _write_overrides(data: dict[str, Any]):
        calls["write_overrides"] = data

    async def _ensure_default_plan(_pool, name: str, defaults: dict[str, Any]):
        calls["ensure_default_plan"] += 1
        assert name
        assert isinstance(defaults.get("sources"), list)

    async def _list_plans(_pool):
        return [
            {
                "id": "p1",
                "name": "默认计划",
                "enabled": True,
                "sources": ["sehuatang"],
                "sections": {"sehuatang": ["国产原创"]},
                "cron_enabled": False,
                "cron_expr": "0 3 * * *",
            }
        ]

    monkeypatch.setattr(plan_store, "ensure_default_plan", _ensure_default_plan)
    monkeypatch.setattr(plan_store, "list_plans", _list_plans)

    # Make overrides deterministic
    _patch_public_runtime_boundary(
        monkeypatch,
        read_overrides=lambda: {"crawler": {"sources": ["sehuatang"]}, "planner": {"enabled": False}},
        write_overrides=_write_overrides,
    )

    r = client.get("/admin/crawler/plans")
    assert r.status_code == 200
    body = _unwrap_success(r.json())
    assert body.get("error") is None
    assert "plans" in body["data"]
    assert calls["ensure_default_plan"] == 1

    # --- create plan ---
    async def _create_plan(*_args, **_kwargs):
        return "p2"

    async def _get_plan(_pool, plan_id: str):
        if plan_id == "p2":
            return {"id": "p2", "name": "计划2", "enabled": True, "sources": ["t66y"], "sections": {"t66y": []}}
        return None

    monkeypatch.setattr(plan_store, "create_plan", _create_plan)
    monkeypatch.setattr(plan_store, "get_plan", _get_plan)

    r = client.post(
        "/admin/crawler/plans",
        json={"name": "计划2", "sources": ["t66y"], "sections": {"t66y": []}, "cron_enabled": False},
    )
    assert r.status_code == 200
    body = _unwrap_success(r.json())
    assert body.get("error") is None
    assert body["data"]["plan"]["id"] == "p2"

    # --- update plan ---
    async def _update_plan(_pool, plan_id: str, patch: dict[str, Any]):
        assert plan_id == "p2"
        assert patch.get("name") == "计划2-改"

    monkeypatch.setattr(plan_store, "update_plan", _update_plan)

    r = client.put("/admin/crawler/plans/p2", json={"name": "计划2-改"})
    assert r.status_code == 200
    body = _unwrap_success(r.json())
    assert body.get("error") is None

    # --- apply plan ---
    # apply_plan reads plan by id; return a full plan shape
    async def _get_plan_for_apply(_pool, plan_id: str):
        assert plan_id == "p1"
        return {
            "id": "p1",
            "name": "默认计划",
            "enabled": True,
            "sources": ["sehuatang"],
            "sections": {"sehuatang": ["国产原创"]},
            "discover_mode": "stop_tid",
            "page_limit": 9,
            "cron_enabled": True,
            "cron_expr": "0 3 * * *",
        }

    monkeypatch.setattr(plan_store, "get_plan", _get_plan_for_apply)

    r = client.post("/admin/crawler/plans/p1/apply")
    assert r.status_code == 200
    body = _unwrap_success(r.json())
    assert body.get("error") is None
    assert body["data"]["applied"] is True
    assert calls["write_overrides"], "apply 必须落盘 overrides（不能静默）"
    assert calls["write_overrides"]["ui"]["active_plan_id"] == "p1"

    # --- run plan once (PR2) ---
    import crawler.runtime as crawler_runtime

    async def _run_plan_once(_state, plan_id: str):
        assert plan_id == "p1"
        return {"run_id": "r1", "plan_id": plan_id}

    monkeypatch.setattr(crawler_runtime, "run_plan_once", _run_plan_once)

    r = client.post("/admin/crawler/plans/p1/run_once")
    assert r.status_code == 200
    body = _unwrap_success(r.json())
    assert body.get("error") is None
    assert body["data"]["run_id"] == "r1"

    # --- delete plan ---
    async def _delete_plan(_pool, plan_id: str):
        assert plan_id == "p2"

    monkeypatch.setattr(plan_store, "delete_plan", _delete_plan)
    r = client.delete("/admin/crawler/plans/p2")
    assert r.status_code == 200
    body = _unwrap_success(r.json())
    assert body.get("error") is None


def test_runs_list_detail_jobs_chain(client: TestClient, monkeypatch):
    _patch_get_pool_ok(monkeypatch)

    import crawler.runs.store as run_store

    async def _list_runs(_pool, plan_id=None, limit=50, offset=0):
        assert limit == 2
        assert offset == 0
        return [{"id": "r1", "plan_id": plan_id, "status": "ok"}]

    async def _get_run(_pool, run_id: str):
        if run_id == "r1":
            return {"id": "r1", "plan_id": "p1", "status": "ok"}
        return None

    async def _list_run_jobs(_pool, run_id: str, limit=200, offset=0):
        assert run_id == "r1"
        return [{"id": "j1", "run_id": run_id}]

    monkeypatch.setattr(run_store, "list_runs", _list_runs)
    monkeypatch.setattr(run_store, "get_run", _get_run)
    monkeypatch.setattr(run_store, "list_run_jobs", _list_run_jobs)

    r = client.get("/admin/crawler/runs?plan_id=p1&limit=2&offset=0")
    assert r.status_code == 200
    body = _unwrap_success(r.json())
    assert body.get("error") is None

    r = client.get("/admin/crawler/runs/r1")
    assert r.status_code == 200
    body = _unwrap_success(r.json())
    assert body.get("error") is None
    assert body["data"]["id"] == "r1"

    r = client.get("/admin/crawler/runs/r1/jobs")
    assert r.status_code == 200
    body = _unwrap_success(r.json())
    assert body.get("error") is None
    assert body["data"]["jobs"][0]["id"] == "j1"


def test_run_detail_returns_404_when_missing(client: TestClient, monkeypatch):
    _patch_get_pool_ok(monkeypatch)

    import crawler.runs.store as run_store

    async def _get_run(_pool, run_id: str):
        assert run_id == "missing"
        return None

    monkeypatch.setattr(run_store, "get_run", _get_run)

    r = client.get("/admin/crawler/runs/missing")
    assert r.status_code == 404
    obj = r.json()
    if "detail" in obj and isinstance(obj.get("detail"), dict):
        assert obj["detail"]["error"] == "RUN_NOT_FOUND"
        assert obj["detail"]["run_id"] == "missing"
    else:
        assert obj.get("success") is False
        msg = str((obj.get("error") or {}).get("message") or "")
        assert "RUN_NOT_FOUND" in msg
        assert "missing" in msg


def test_subscriptions_crud_and_scan_chain(client: TestClient, monkeypatch):
    _patch_get_pool_ok(monkeypatch)

    import crawler.subscriptions.loop as sub_loop
    import crawler.subscriptions.scans as scan_store
    import crawler.subscriptions.store as sub_store

    # CRUD
    async def _create_subscription(*_args, **_kwargs):
        return "s1"

    async def _list_subscriptions(_pool):
        return [{"id": "s1", "name": "订阅1", "is_enabled": True}]

    async def _update_subscription(*_args, **_kwargs):
        return None

    async def _delete_subscription(_pool, sub_id: str):
        assert sub_id == "s1"

    monkeypatch.setattr(sub_store, "create_subscription", _create_subscription)
    monkeypatch.setattr(sub_store, "list_subscriptions", _list_subscriptions)
    monkeypatch.setattr(sub_store, "update_subscription", _update_subscription)
    monkeypatch.setattr(sub_store, "delete_subscription", _delete_subscription)

    r = client.post(
        "/admin/crawler/subscribe",
        json={
            "name": "订阅1",
            "deliver_to": "115",
            "save_path": "/",
            "sources": ["sehuatang"],
            "sections_by_source": {"sehuatang": ["国产原创"]},
            "keywords": ["ABC"],
        },
    )
    assert r.status_code == 200
    body = _unwrap_success(r.json())
    assert body.get("error") is None

    r = client.get("/admin/crawler/subscriptions")
    assert r.status_code == 200
    body = _unwrap_success(r.json())
    assert body.get("error") is None
    assert body["data"][0]["id"] == "s1"

    r = client.patch("/admin/crawler/subscriptions/s1", json={"is_enabled": False})
    assert r.status_code == 200
    body = _unwrap_success(r.json())
    assert body.get("error") is None

    # Scan status/history
    async def _list_scans(_pool, subscription_id=None, limit=1, offset=0):
        return [{"id": "scan1", "trigger": "cron", "created_at": "2026-01-01T00:00:00Z"}]

    async def _get_scan(_pool, scan_id: str):
        return {"id": scan_id}

    async def _list_scan_tasks(_pool, scan_id: str, limit=200, offset=0):
        return [{"id": "t1", "scan_id": scan_id}]

    monkeypatch.setattr(scan_store, "list_scans", _list_scans)
    monkeypatch.setattr(scan_store, "get_scan", _get_scan)
    monkeypatch.setattr(scan_store, "list_scan_tasks", _list_scan_tasks)

    r = client.get("/admin/crawler/subscriptions/scan_status")
    assert r.status_code == 200
    body = _unwrap_success(r.json())
    assert body.get("error") is None
    assert body["data"]["last_scan"]["id"] == "scan1"

    # Manual scan/run
    async def _run_subscription_scan(_pool, **kwargs):
        # both scan_now and run_now hit here
        return {"scan_id": "scan2", "trigger": kwargs.get("trigger")}

    monkeypatch.setattr(sub_loop, "run_subscription_scan", _run_subscription_scan)

    r = client.post("/admin/crawler/subscriptions/scan_now")
    assert r.status_code == 200
    body = _unwrap_success(r.json())
    assert body.get("error") is None
    assert body["data"]["scan_id"] == "scan2"

    r = client.post("/admin/crawler/subscriptions/s1/run_now")
    assert r.status_code == 200
    body = _unwrap_success(r.json())
    assert body.get("error") is None
    assert body["data"]["trigger"] == "manual_sub"

    # Scan records endpoints
    r = client.get("/admin/crawler/subscription_scans?limit=1&offset=0")
    assert r.status_code == 200
    body = _unwrap_success(r.json())
    assert body.get("error") is None

    r = client.get("/admin/crawler/subscription_scans/scan1")
    assert r.status_code == 200
    body = _unwrap_success(r.json())
    assert body.get("error") is None

    r = client.get("/admin/crawler/subscription_scans/scan1/tasks")
    assert r.status_code == 200
    body = _unwrap_success(r.json())
    assert body.get("error") is None


def test_tasks_list_and_retry_chain(client: TestClient, monkeypatch):
    _patch_get_pool_ok(monkeypatch)

    # usecases.tasks uses pool queries; patch the method instead for a stable chain smoke test
    import services.crawler.usecases as uc

    calls: dict[str, list[Any]] = {"retry_task": [], "retry_failed": []}

    async def _fake_tasks(self, limit=50, offset=0, status="", deliver_to=""):
        assert limit == 1
        return {"ok": True, "data": {"tasks": [{"id": "t1", "status": "failed"}]}, "meta": {}, "error": None}

    async def _fake_retry_task(self, task_id: str):
        calls["retry_task"].append(task_id)
        assert task_id == "t1"
        return {"ok": True, "data": {"retried": True}, "meta": {}, "error": None}

    async def _fake_retry_failed(self, limit: int = 200):
        calls["retry_failed"].append(limit)
        assert limit == 7
        return {"ok": True, "data": {"retried": limit}, "meta": {}, "error": None}

    monkeypatch.setattr(uc.CrawlerAdminUsecase, "tasks", _fake_tasks)
    monkeypatch.setattr(uc.CrawlerAdminUsecase, "retry_task", _fake_retry_task)
    monkeypatch.setattr(uc.CrawlerAdminUsecase, "retry_failed", _fake_retry_failed)

    r = client.get("/admin/crawler/tasks?limit=1&offset=0")
    assert r.status_code == 200
    body = _unwrap_success(r.json())
    assert body.get("error") is None
    assert body["data"]["tasks"][0]["id"] == "t1"

    r = client.post("/admin/crawler/tasks/t1/retry")
    assert r.status_code == 200
    body = _unwrap_success(r.json())
    assert body.get("error") is None
    assert calls["retry_task"] == ["t1"]

    r = client.post("/admin/crawler/tasks/retry_failed?limit=7")
    assert r.status_code == 200
    body = _unwrap_success(r.json())
    assert body.get("error") is None
    assert body["data"]["retried"] == 7
    assert calls["retry_task"] == ["t1"]
    assert calls["retry_failed"] == [7]


def test_retry_failed_returns_controlled_error_envelope_when_store_raises(client: TestClient, monkeypatch):
    _patch_get_pool_ok(monkeypatch)

    import crawler.subscriptions.store as subscription_store

    async def _boom_retry_failed_tasks(_pool, limit: int = 200):
        assert limit == 7
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(subscription_store, "retry_failed_tasks", _boom_retry_failed_tasks)

    r = client.post("/admin/crawler/tasks/retry_failed?limit=7")
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is False
    assert body["data"] is None
    assert body["error"]["code"] == "HTTP_ERROR"
    assert "DB_ERROR" in body["error"]["message"]
    assert "retry_failed_tasks_failed" in body["error"]["message"]
    assert body["error"]["details"]["http_status"] == 200
    assert body["error"]["details"]["payload"]["meta"]["hint"] == "Check DB schema/permissions and ensure crawler.crawler_delivery_tasks exists."


def test_meta_hides_source_mode_switches(client: TestClient):
    r = client.get("/admin/crawler/meta")
    assert r.status_code == 200
    body = _unwrap_success(r.json())
    assert body.get("error") is None
    data = body["data"]
    assert "modes" not in data
    assert data["defaults"] == {"source": "sehuatang"}


def test_returns_503_with_hint_when_db_pool_not_ready(client: TestClient, monkeypatch):
    _patch_get_pool_503(monkeypatch)

    # Pick representative endpoints that require pool
    for method, url in [
        ("GET", "/admin/crawler/plans"),
        ("GET", "/admin/crawler/runs"),
        ("GET", "/admin/crawler/subscriptions"),
    ]:
        r = client.request(method, url)
        assert r.status_code == 503, (method, url, r.status_code, r.text)
        obj = r.json()
        # project-wide HTTP exception handler may wrap FastAPI HTTPException
        if "detail" in obj and isinstance(obj.get("detail"), dict):
            assert "hint" in obj["detail"]
        else:
            assert obj.get("success") is False
            msg = str((obj.get("error") or {}).get("message") or "")
            assert "crawler DB pool not ready" in msg
            assert "hint" in msg


def test_run_once_returns_503_with_hint_when_db_pool_not_ready(client: TestClient, monkeypatch):
    _patch_get_pool_503(monkeypatch)

    r = client.post("/admin/crawler/run_once")
    assert r.status_code == 503, (r.status_code, r.text)

    obj = r.json()
    if "detail" in obj and isinstance(obj.get("detail"), dict):
        assert "hint" in obj["detail"]
    else:
        assert obj.get("success") is False
        msg = str((obj.get("error") or {}).get("message") or "")
        assert "crawler DB pool not ready" in msg
        assert "hint" in msg
