from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from admin import routes_crawler_api as crawler_api
from admin.routes_base import get_admin_user
from core.bootstrap import create_app
from crawler import runtime as crawler_runtime
from crawler.models.types import CrawlJob
from services.crawler.usecases import CrawlerAdminUsecase


class StubUsecase:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.returns: dict[str, Any] = {}

    def _set(self, name: str, value: Any) -> None:
        self.returns[name] = value

    def _record(self, name: str, **kwargs: Any) -> Any:
        self.calls.append((name, kwargs))
        return self.returns.get(name, {"ok": True, "data": {}, "meta": {}, "error": None})

    async def list_plans(self) -> Any:
        return self._record("list_plans")

    async def list_runs(self, *, plan_id: str | None = None, limit: int = 50, offset: int = 0) -> Any:
        return self._record("list_runs", plan_id=plan_id, limit=limit, offset=offset)

    async def create_plan(self, body: dict[str, Any]) -> Any:
        return self._record("create_plan", body=body)

    async def run_plan_once(self, *, plan_id: str) -> Any:
        return self._record("run_plan_once", plan_id=plan_id)


@pytest.fixture()
def stub_uc(monkeypatch: pytest.MonkeyPatch) -> StubUsecase:
    stub = StubUsecase()
    monkeypatch.setattr(crawler_api, "_uc", lambda _request: stub)
    return stub


@pytest.fixture()
def client(stub_uc: StubUsecase, monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> TestClient:  # noqa: ARG001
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


@pytest.fixture()
def real_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> TestClient:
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


def _ok_data(body: dict[str, Any]) -> Any:
    assert body.get("success") is True, body
    return body.get("data")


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
    data = _ok_data(resp.json())
    calls = [call for call in stub_uc.calls if call[0] == "create_plan"]
    assert calls and calls[0][1]["body"]["sources"] == ["sehuatang", "t66y", "x1080x"]
    assert calls[0][1]["body"]["sections"] == {
        "sehuatang": ["亚洲无码"],
        "t66y": ["高清中文字幕"],
        "x1080x": ["中文字幕"],
    }
    assert calls[0][1]["body"]["page_limit"] == 2
    assert calls[0][1]["body"]["keywords"] == ["中字"]
    assert data["sources"] == ["sehuatang", "t66y", "x1080x"]
    assert data["sections_by_source"] == {
        "sehuatang": ["亚洲无码"],
        "t66y": ["高清中文字幕"],
        "x1080x": ["中文字幕"],
    }
    assert data["sections"] == ["亚洲无码", "高清中文字幕", "中文字幕"]
    assert data["page_limit"] == 2
    assert data["keywords"] == ["中字"]
    assert data["freq"] == "manual"


def test_tasks_run_route_flows_through_real_usecase_handler_and_runtime(
    real_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = _three_source_plan()

    async def fake_runtime_run_plan_once(app_state: Any, *, plan_id: str) -> dict[str, Any]:
        del app_state
        return {"run_id": "run-http-only-1", "plan_id": plan_id, "processed": 3, "failed": 0, "stop_reason": "queue_empty"}

    async def fake_list_plans(self) -> dict[str, Any]:
        return {"ok": True, "data": {"plans": [plan]}, "meta": {}, "error": None}

    async def fake_list_runs(self, *, plan_id: str | None = None, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        del plan_id, limit, offset
        return {"ok": True, "data": {"runs": []}, "meta": {}, "error": None}

    monkeypatch.setattr(crawler_runtime, "run_plan_once", fake_runtime_run_plan_once)
    monkeypatch.setattr(CrawlerAdminUsecase, "list_plans", fake_list_plans)
    monkeypatch.setattr(CrawlerAdminUsecase, "list_runs", fake_list_runs)

    resp = real_client.post("/admin/crawler/api/tasks/run?id=p-http-only-1")

    assert resp.status_code == 200, resp.text
    data = _ok_data(resp.json())
    assert data["task"]["id"] == "p-http-only-1"
    assert data["task"]["sources"] == ["sehuatang", "t66y", "x1080x"]
    assert data["got"] == 0


@pytest.mark.asyncio
async def test_run_plan_once_processes_three_source_jobs_through_http_queue(monkeypatch: pytest.MonkeyPatch) -> None:
    pool = object()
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

    async def fake_create_run(pool_arg, *, plan, trigger, scheduled_for, trace_id):  # type: ignore[no-untyped-def]
        del trigger, scheduled_for, trace_id
        assert pool_arg is pool
        assert plan["id"] == "p-http-only-1"
        return "run-http-only-1"

    async def fake_plan_tick(pool_arg, *, plan, run_id):  # type: ignore[no-untyped-def]
        assert pool_arg is pool
        assert plan["id"] == "p-http-only-1"
        assert run_id == "run-http-only-1"
        return 3

    async def fake_pick_one_job_for_run(pool_arg, *, queue, worker_id, run_id):  # type: ignore[no-untyped-def]
        del worker_id
        assert pool_arg is pool
        assert queue == "http"
        assert run_id == "run-http-only-1"
        return jobs.pop(0) if jobs else None

    async def fake_mark_heartbeat(pool_arg, job_id, *, progress_done=0, progress_total=0):  # type: ignore[no-untyped-def]
        del pool_arg, progress_done, progress_total
        seen.append(f"heartbeat:{job_id}")

    async def fake_run_job(pool_arg, job, ctx):  # type: ignore[no-untyped-def]
        assert pool_arg is pool
        assert ctx["web_access_enabled"] is True
        assert ctx["web_access_max_attempts"] == 2
        assert ctx["x1080x_base_url"] == "https://agaghhh.cc"
        assert ctx["t66y_base_url"] == "https://t66y.com"
        assert ctx["sehuatang_domain"] == "https://sehuatang.org"
        seen.append(f"run:{job.source}:{job.kind}:{job.queue}")
        return {"ok": True, "saved": 1, "mode": "http", "stealth_backend": None}

    async def fake_mark_done(pool_arg, job_id, result):  # type: ignore[no-untyped-def]
        del pool_arg, result
        seen.append(f"done:{job_id}")

    async def fake_try_finalize_run(pool_arg, *, run_id):  # type: ignore[no-untyped-def]
        assert pool_arg is pool
        assert run_id == "run-http-only-1"

    async def fake_wait_for_delayed_run_job(pool_arg, *, run_id, queue, start_ts, max_seconds):  # type: ignore[no-untyped-def]
        del start_ts, max_seconds
        assert pool_arg is pool
        assert run_id == "run-http-only-1"
        assert queue == "http"
        return "queue_empty"

    monkeypatch.setattr(crawler_runtime, "ensure_pool", fake_ensure_pool)
    monkeypatch.setattr(crawler_runtime, "get_plan", fake_get_plan)
    monkeypatch.setattr(crawler_runtime, "create_run", fake_create_run)
    monkeypatch.setattr(crawler_runtime, "plan_tick", fake_plan_tick)
    monkeypatch.setattr(crawler_runtime, "pick_one_job_for_run", fake_pick_one_job_for_run)
    monkeypatch.setattr(crawler_runtime, "mark_heartbeat", fake_mark_heartbeat)
    monkeypatch.setattr(crawler_runtime, "run_job", fake_run_job)
    monkeypatch.setattr(crawler_runtime, "mark_done", fake_mark_done)
    monkeypatch.setattr(crawler_runtime, "try_finalize_run", fake_try_finalize_run)
    monkeypatch.setattr(crawler_runtime, "_wait_for_delayed_run_job", fake_wait_for_delayed_run_job)
    monkeypatch.setattr(crawler_runtime, "load_crawler_config", _runtime_cfg)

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


def _runtime_cfg() -> SimpleNamespace:
    return SimpleNamespace(
        sources=["sehuatang", "t66y", "x1080x"],
        planner_enabled=True,
        db_path="ignored.sqlite3",
        http_concurrency=1,
        t66y_sections=("高清中文字幕",),
        x1080x_sections=("中文字幕",),
        x1080x_base_url="https://agaghhh.cc",
        x1080x_fid=244,
        x1080x_page_limit=2,
        web_access_enabled=True,
        web_access_timeout_s=25.0,
        web_access_max_attempts=2,
        web_access_session_ttl_s=3600.0,
        web_access_preheat_enabled=False,
        web_access_preheat_interval_s=900.0,
        circuit_fail_threshold=3,
        circuit_cool_down_s=120.0,
        circuit_cool_down_jitter_s=0.0,
        network_user_agent="UA/1.0",
        network_proxy_url="",
        network_timeout_s=20,
        network_locale="zh-CN",
        network_timezone_id="Asia/Shanghai",
        browser_type="chromium",
        heartbeat_interval_s=20,
        job_stale_timeout_s=120,
        delivery_stale_timeout_s=120,
        reaper_interval_s=60,
        sehuatang_page_limit=2,
        sehuatang_discover_mode="stop_tid",
        poll_interval_ms=100,
    )
