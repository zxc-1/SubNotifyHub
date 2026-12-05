from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from admin import routes_crawler_api as crawler_api
from admin.routes_base import get_admin_user
from core.bootstrap import create_app
from crawler import runtime as crawler_runtime
from crawler.models.types import CrawlJob
from tests.integration.admin_crawler_api_fixtures import StubUsecase
from tests.integration.test_admin_crawler_api import _ok_data


@pytest.fixture()
def stub_uc(monkeypatch: pytest.MonkeyPatch) -> StubUsecase:
    stub = StubUsecase()
    monkeypatch.setattr(crawler_api, "_uc", lambda _request: stub)
    return stub


@pytest.fixture()
def client(stub_uc: StubUsecase, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> TestClient:  # noqa: ARG001
    monkeypatch.setenv("CRAWLER_DB_PATH", str(tmp_path / "crawler.db"))
    monkeypatch.setenv("CRAWLER_OVERRIDES_FILE", str(tmp_path / "overrides.json"))
    monkeypatch.setenv("TG_BOT_DB_PATH", str(tmp_path / "tg_bot.db"))
    monkeypatch.setenv("TG_BOT_POLL_OFFSET_PATH", str(tmp_path / "tg_bot_offset.json"))
    monkeypatch.setenv("BLOB_STORE_DIR", str(tmp_path / "blob"))
    monkeypatch.setenv("NOTIFIER_DEADLETTER_DIR", str(tmp_path / "deadletter"))
    monkeypatch.setenv("ADMIN_PASSWORD_FILE", str(tmp_path / "admin.json"))

    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    with TestClient(app) as c:
        yield c


def _three_source_plan() -> dict[str, Any]:
    return {
        "id": "p-http-only-1",
        "name": "三源 HTTP-only 计划",
        "enabled": True,
        "sources": ["sehuatang", "t66y", "x1080x"],
        "sections": {
            "sehuatang": ["亚洲无码"],
            "t66y": ["高清中文字幕"],
            "x1080x": ["中文字幕"],
        },
        "keywords": ["中字"],
        "page_limit": 2,
        "cron_enabled": False,
        "cron_expr": "",
    }


def test_tasks_upsert_creates_three_source_plan_via_api(client: TestClient, stub_uc: StubUsecase) -> None:
    plan = _three_source_plan()
    stub_uc._set("create_plan", {"ok": True, "data": {"plan": plan}, "meta": {}, "error": None})
    stub_uc._set("list_plans", {"ok": True, "data": {"plans": [plan]}, "meta": {}, "error": None})
    stub_uc._set("list_runs", {"ok": True, "data": {"runs": []}, "meta": {}, "error": None})

    resp = client.post(
        "/admin/crawler/api/tasks/upsert",
        json={
            "name": "三源 HTTP-only 计划",
            "sources": ["sehuatang", "t66y", "x1080x"],
            "sections_by_source": {
                "sehuatang": ["亚洲无码"],
                "t66y": ["高清中文字幕"],
                "x1080x": ["中文字幕"],
            },
            "page_limit": 2,
            "keywords": ["中字"],
            "freq": "manual",
        },
    )

    assert resp.status_code == 200, resp.text
    calls = [call for call in stub_uc.calls if call[0] == "create_plan"]
    assert calls and calls[0][1]["body"]["sources"] == ["sehuatang", "t66y", "x1080x"]
    assert calls[0][1]["body"]["sections"] == {
        "sehuatang": ["亚洲无码"],
        "t66y": ["高清中文字幕"],
        "x1080x": ["中文字幕"],
    }
    assert calls[0][1]["body"]["page_limit"] == 2
    assert calls[0][1]["body"]["keywords"] == ["中字"]
    data = _ok_data(resp.json())
    assert data["sources"] == ["sehuatang", "t66y", "x1080x"]
    assert data["sections_by_source"] == {
        "sehuatang": ["亚洲无码"],
        "t66y": ["高清中文字幕"],
        "x1080x": ["中文字幕"],
    }
    assert data["sections"] == ["亚洲无码", "高清中文字幕", "中文字幕"]
    assert data["freq"] == "manual"


def test_tasks_run_reports_busy_scheduled_run_as_error_code(client: TestClient, stub_uc: StubUsecase) -> None:
    # 前端按 error.code == PLAN_RUN_BUSY 提示「定时抓取还在进行」，不报运行失败
    details = {"run_id": "run-cron-1", "trigger": "cron"}
    error = {"code": "PLAN_RUN_BUSY", "message": "定时抓取还在进行", "details": details}
    stub_uc._set("run_plan_once", {"ok": False, "data": None, "meta": {}, "error": error})

    resp = client.post("/admin/crawler/api/tasks/run?id=p-http-only-1")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["success"] is False
    assert body["error"]["code"] == "PLAN_RUN_BUSY"
    assert body["error"]["details"] == details


def test_tasks_run_routes_to_run_plan_once_via_api(client: TestClient, stub_uc: StubUsecase) -> None:
    plan = _three_source_plan()
    stub_uc._set("run_plan_once", {"ok": True, "data": {"run_id": "run-http-only-1", "plan_id": plan["id"]}, "meta": {}, "error": None})
    stub_uc._set("list_plans", {"ok": True, "data": {"plans": [plan]}, "meta": {}, "error": None})
    stub_uc._set("list_runs", {"ok": True, "data": {"runs": []}, "meta": {}, "error": None})

    resp = client.post("/admin/crawler/api/tasks/run?id=p-http-only-1")

    assert resp.status_code == 200, resp.text
    calls = [call for call in stub_uc.calls if call[0] == "run_plan_once"]
    assert calls and calls[0][1]["plan_id"] == "p-http-only-1"
    data = _ok_data(resp.json())
    assert data["task"]["id"] == "p-http-only-1"
    assert data["got"] == 0


# 采集服务开着时立即运行跑完自己那段就返回，剩下的作业还在后台 worker 手里；前端据此不报「完成」。
# 读不到这一轮的状态（没有 run_status）时按原来的处理，当作跑完。
@pytest.mark.parametrize(
    ("run", "expected"),
    [
        ({"run_status": "running", "workers_active": True}, {"run_status": "running", "workers_active": True}),
        ({"run_status": "running", "workers_active": False}, {"run_status": "running", "workers_active": False}),
        ({"run_status": "success", "workers_active": True}, {"run_status": "success", "workers_active": True}),
        ({}, {"run_status": "", "workers_active": False}),
    ],
    ids=["tail-in-workers", "tail-nobody-runs", "finished", "status-unknown"],
)
def test_tasks_run_reports_whether_the_run_is_still_going(client: TestClient, stub_uc: StubUsecase, run: dict[str, Any], expected: dict[str, Any]) -> None:
    plan = _three_source_plan()
    stub_uc._set("run_plan_once", {"ok": True, "data": {"run_id": "run-http-only-1", "plan_id": plan["id"], **run}, "meta": {}, "error": None})
    stub_uc._set("list_plans", {"ok": True, "data": {"plans": [plan]}, "meta": {}, "error": None})
    stub_uc._set("list_runs", {"ok": True, "data": {"runs": []}, "meta": {}, "error": None})

    data = _ok_data(client.post("/admin/crawler/api/tasks/run?id=p-http-only-1").json())

    assert {key: data[key] for key in expected} == expected


@pytest.mark.asyncio
async def test_run_plan_once_processes_three_source_jobs_through_http_queue(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Pool:
        async def fetchone_optional(self, *_args: Any, **_kwargs: Any) -> dict[str, Any]:
            return {"pending_count": 0, "ready_count": 0, "next_run_after": None}

    pool = _Pool()
    jobs = [
        CrawlJob(id="job-sht", queue="http", source="sehuatang", kind="discover", params={"section": "亚洲无码", "page_limit": 2}),
        CrawlJob(id="job-t66y", queue="http", source="t66y", kind="discover", params={"section": "高清中文字幕"}),
        CrawlJob(id="job-x1080x", queue="http", source="x1080x", kind="discover", params={"section": "中文字幕", "page_limit": 2}),
    ]
    seen: list[str] = []

    async def fake_ensure_pool(app_state=None):  # type: ignore[no-untyped-def]
        del app_state
        return pool

    async def fake_get_plan(pool_arg, *, plan_id):  # type: ignore[no-untyped-def]
        assert pool_arg is pool
        assert plan_id == "p-http-only-1"
        return {**_three_source_plan(), "discover_mode": "stop_tid"}

    async def fake_find_live_run(pool_arg, *, plan_id, workers_active, stale_after_s):  # type: ignore[no-untyped-def]
        del plan_id, workers_active, stale_after_s
        assert pool_arg is pool
        return None

    async def fake_create_run(pool_arg, *, plan, trigger, scheduled_for, trace_id):  # type: ignore[no-untyped-def]
        del plan, trigger, scheduled_for, trace_id
        assert pool_arg is pool
        return "run-http-only-1"

    async def fake_plan_tick(pool_arg, *, plan, run_id):  # type: ignore[no-untyped-def]
        assert pool_arg is pool
        assert plan["id"] == "p-http-only-1"
        assert run_id == "run-http-only-1"
        return 3

    async def fake_pick_one_job_for_run(pool_arg, queue, worker_id, run_id):  # type: ignore[no-untyped-def]
        del worker_id
        assert pool_arg is pool
        assert queue == "http"
        assert run_id == "run-http-only-1"
        return jobs.pop(0) if jobs else None

    async def fake_mark_heartbeat(pool_arg, job_id, *args, **kwargs):  # type: ignore[no-untyped-def]
        del pool_arg, args, kwargs
        seen.append(f"heartbeat:{job_id}")

    async def fake_run_job(pool_arg, job, ctx):  # type: ignore[no-untyped-def]
        assert pool_arg is pool
        assert ctx["web_access_enabled"] is True
        assert ctx["web_access_max_attempts"] == 2
        assert ctx["x1080x_base_url"] == "https://agaghhh.cc"
        assert ctx["t66y_base_url"] == "https://t66y.com"
        assert ctx["sehuatang_domain"] == "https://sehuatang.org"
        seen.append(f"run:{job.source}:{job.kind}:{job.queue}")
        return {"ok": True, "saved": 1}

    async def fake_mark_done(pool_arg, job_id, result):  # type: ignore[no-untyped-def]
        del pool_arg, result
        seen.append(f"done:{job_id}")

    async def fake_try_finalize_run(_pool, *, run_id, final=False):  # type: ignore[no-untyped-def]
        del _pool, run_id, final

    monkeypatch.setenv("CRAWLER_RUN_ONCE_MAX_JOBS", "10")
    monkeypatch.setattr(crawler_runtime, "ensure_pool", fake_ensure_pool)
    monkeypatch.setattr(crawler_runtime, "get_plan", fake_get_plan)
    monkeypatch.setattr(crawler_runtime, "find_live_run", fake_find_live_run)
    monkeypatch.setattr(crawler_runtime, "create_run", fake_create_run)
    monkeypatch.setattr(crawler_runtime, "plan_tick", fake_plan_tick)
    monkeypatch.setattr(crawler_runtime, "pick_one_job_for_run", fake_pick_one_job_for_run)
    monkeypatch.setattr(crawler_runtime, "mark_heartbeat", fake_mark_heartbeat)
    monkeypatch.setattr(crawler_runtime, "run_job", fake_run_job)
    monkeypatch.setattr(crawler_runtime, "mark_done", fake_mark_done)
    monkeypatch.setattr(crawler_runtime, "try_finalize_run", fake_try_finalize_run)

    result = await crawler_runtime.run_plan_once(plan_id="p-http-only-1")

    assert result["ok"] is True
    assert result["processed"] == 3
    assert seen == [
        "heartbeat:job-sht",
        "run:sehuatang:discover:http",
        "done:job-sht",
        "heartbeat:job-t66y",
        "run:t66y:discover:http",
        "done:job-t66y",
        "heartbeat:job-x1080x",
        "run:x1080x:discover:http",
        "done:job-x1080x",
    ]
