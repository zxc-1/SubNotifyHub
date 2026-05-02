from __future__ import annotations

import sys
import types
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import HTTPException

from core.exceptions.base import ExternalServiceError
from services.crawler import admin_runtime_snapshot as crawler_admin_runtime_snapshot
from services.crawler import usecases as crawler_usecases
from services.crawler.handler_context import CrawlerHandlerContext
from services.crawler.plan_service import CrawlerPlanService
from services.crawler.query_service import CrawlerQueryService
from services.crawler.usecases import CrawlerAdminUsecase


def test_crawler_usecases_no_longer_owns_runtime_snapshot_helpers() -> None:
    source = Path("services/crawler/usecases.py").read_text(encoding="utf-8")

    assert "def load_crawler_config_snapshot" not in source
    assert "def query_db_health" not in source
    assert "def _resolve_ui_runtime_boundary" not in source
    assert "globals()." not in source


def test_status_helper_functions_exist() -> None:
    helper_names = [
        "load_crawler_config_snapshot",
        "query_db_health",
        "query_cd2_health",
        "query_circuit_status",
        "query_subscription_status",
        "query_queue_status",
        "build_status_response",
    ]
    for helper_name in helper_names:
        assert callable(getattr(crawler_usecases, helper_name, None)), helper_name


def test_items_helper_functions_exist() -> None:
    helper_names = [
        "parse_items_query",
        "query_items_page",
        "map_item_row",
        "build_items_response",
    ]
    for helper_name in helper_names:
        assert callable(getattr(crawler_usecases, helper_name, None)), helper_name


def test_crawler_usecases_removed_from_broad_exception_baseline() -> None:
    baseline = Path("tools/baselines/broad_exception_paths.txt").read_text(encoding="utf-8").splitlines()
    assert "services/crawler/usecases.py::query_cd2_health" not in baseline


def test_parse_items_query_normalizes_values() -> None:
    parse_items_query = getattr(crawler_usecases, "parse_items_query", None)
    assert callable(parse_items_query)

    query = parse_items_query(
        limit=0,
        offset=3,
        cursor="",
        q="  keyword  ",
        source=" sehuatang ",
        section=" 高清中文字幕 ",
        status=" Delivered ",
        range=" 7D ",
        sort=" Oldest ",
    )

    assert query["limit"] == 50
    assert query["offset"] == 3
    assert query["q"] == "keyword"
    assert query["source"] == "sehuatang"
    assert query["section"] == "高清中文字幕"
    assert query["status"] == "delivered"
    assert query["range"] == "7d"
    assert query["sort"] == "oldest"


def test_map_item_row_builds_cover_and_status() -> None:
    map_item_row = getattr(crawler_usecases, "map_item_row", None)
    assert callable(map_item_row)

    row = map_item_row(
        {
            "id": "101",
            "preview_images": '["https://img.example/a.jpg", "https://img.example/b.jpg"]',
            "delivered": 0,
            "failed": 1,
            "created_at": datetime(2026, 3, 22, 12, 0, 0),
        }
    )

    assert row["cover_url"] == "https://img.example/a.jpg"
    assert row["failed"] is True
    assert row["status"] == "failed"


def test_map_item_row_splits_nested_comma_joined_preview_images() -> None:
    map_item_row = getattr(crawler_usecases, "map_item_row", None)
    assert callable(map_item_row)

    row = map_item_row(
        {
            "id": "102",
            "preview_images": '["https://img.example/a.jpg,https://img.example/b.jpg"]',
            "delivered": 0,
            "failed": 0,
        }
    )

    assert row["cover_url"] == "https://img.example/a.jpg"


def test_map_item_row_prefers_first_cover_candidate_when_available() -> None:
    map_item_row = getattr(crawler_usecases, "map_item_row", None)
    assert callable(map_item_row)

    row = map_item_row(
        {
            "id": "103",
            "preview_images": ('["https://www.hxmmdd.com/pics/off/demo.jpg,https://imgfor80.me/images/demo_s.jpg"]'),
            "delivered": 0,
            "failed": 0,
        }
    )

    assert row["cover_url"] == "https://www.hxmmdd.com/pics/off/demo.jpg"


def test_build_status_response_keeps_json_shape() -> None:
    build_status_response = getattr(crawler_usecases, "build_status_response", None)
    assert callable(build_status_response)

    resp = build_status_response(
        config_snapshot={
            "crawler_enabled": True,
            "cron_enabled": False,
            "cron_expr": "",
            "enabled115": True,
            "enabled_cd2": False,
            "notify_enabled": True,
            "browser_type": "firefox",
            "web_access_enabled": True,
            "web_access_timeout_s": 17.0,
            "web_access_max_attempts": 3,
            "web_access_session_ttl_s": 900.0,
            "web_access_preheat_enabled": True,
            "web_access_preheat_interval_s": 120.0,
            "circuit_fail_threshold": 4,
            "circuit_cool_down_s": 60.0,
            "circuit_cool_down_jitter_s": 30.0,
        },
        db_health={"ok": True, "path_masked": "/tmp/crawler.db", "path": "/tmp/crawler.db"},
        cd2_health={"cd2_ok": False},
        circuit_status={
            "rows": [{"key": "k", "host": "h", "fails": 3, "is_open": True, "cool_down_left_s": 2.5}],
            "hosts": [{"key": "k", "host": "h", "fails": 3, "is_open": True, "cool_down_left_s": 2.5}],
            "open_hosts": 1,
            "max_failures": 3,
            "max_cool_down_left_s": 2.5,
        },
        web_access_report={"metrics": {"rows": [], "totals": {}}, "health": [], "sessions": [], "domain_governance": []},
        subscription_status={
            "ok": True,
            "total": 4,
            "enabled": 3,
            "running_scans": 1,
            "last_status": "success",
            "last_scan_at": "",
            "last_scan_id": "",
            "cron_expr": "*/2 * * * *",
        },
        queue_status={
            "ok": True,
            "jobs": {"pending": 1, "running": 0, "failed": 0, "http_pending": 1, "http_running": 0, "browser_pending": 0, "browser_running": 0},
            "delivery": {"pending": 0, "running": 0, "submitted": 0, "failed": 0},
        },
    )

    assert resp["ok"] is True
    data = resp["data"]
    assert data["crawler"]["enabled"] is True
    assert data["db"]["path_masked"] == "/tmp/crawler.db"
    assert data["deliver"]["to115"] is True
    assert data["web_access"]["browser_type"] == "firefox"
    assert data["subs"]["running_scans"] == 1
    assert data["queue"]["jobs"]["http_pending"] == 1
    assert data["circuit"]["stats"]["open_hosts"] == 1


@pytest.mark.asyncio
async def test_status_preserves_response_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    uc = CrawlerAdminUsecase(request)

    monkeypatch.setattr(crawler_usecases, "load_crawler_config_snapshot", lambda: {"crawler_enabled": True, "cron_expr": ""})
    monkeypatch.setattr(crawler_usecases, "query_db_health", lambda snapshot: {"ok": True, "path_masked": "", "path": ""})
    monkeypatch.setattr(crawler_usecases, "query_cd2_health", lambda snapshot, *, db_health: {"cd2_ok": False})
    monkeypatch.setattr(
        crawler_usecases,
        "query_circuit_status",
        lambda: {"rows": [], "hosts": [], "open_hosts": 0, "max_failures": 0, "max_cool_down_left_s": 0.0},
    )
    monkeypatch.setattr(
        crawler_usecases,
        "query_subscription_status",
        lambda pool, *, cron_expr: {
            "ok": True,
            "cron_expr": cron_expr,
            "total": 0,
            "enabled": 0,
            "running_scans": 0,
            "last_status": "",
            "last_scan_at": "",
            "last_scan_id": "",
        },
    )
    monkeypatch.setattr(
        crawler_usecases,
        "query_queue_status",
        lambda pool: {
            "ok": True,
            "jobs": {"pending": 0, "running": 0, "failed": 0, "http_pending": 0, "http_running": 0, "browser_pending": 0, "browser_running": 0},
            "delivery": {"pending": 0, "running": 0, "submitted": 0, "failed": 0},
        },
    )
    monkeypatch.setattr(crawler_usecases, "build_status_response", lambda **_kwargs: {"ok": True, "data": {"crawler": {"enabled": True}}})
    monkeypatch.setattr(
        crawler_usecases,
        "_load_web_access_report",
        lambda _request: {
            "metrics": {"rows": [], "totals": {}},
            "health": [],
            "sessions": [],
            "domain_governance": [],
        },
    )

    async def _fake_get_pool(_request):
        return object()

    monkeypatch.setattr(crawler_usecases, "_get_pool", _fake_get_pool)

    resp = await uc.status()

    assert {"ok", "data", "meta", "error"} <= set(resp)
    assert resp["ok"] is True
    assert resp["meta"] == {}
    assert resp["error"] is None
    assert resp["data"]["crawler"]["enabled"] is True


@pytest.mark.asyncio
async def test_status_uses_split_helpers(monkeypatch: pytest.MonkeyPatch) -> None:
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    uc = CrawlerAdminUsecase(request)

    monkeypatch.setattr(crawler_usecases, "load_crawler_config_snapshot", lambda: {"crawler_enabled": True})
    monkeypatch.setattr(crawler_usecases, "query_db_health", lambda snapshot: {"ok": True, "path_masked": "", "path": ""})
    monkeypatch.setattr(crawler_usecases, "query_cd2_health", lambda snapshot, *, db_health: {"cd2_ok": True})
    monkeypatch.setattr(
        crawler_usecases,
        "query_circuit_status",
        lambda: {"rows": [], "hosts": [], "open_hosts": 0, "max_failures": 0, "max_cool_down_left_s": 0.0},
    )
    monkeypatch.setattr(
        crawler_usecases,
        "query_subscription_status",
        lambda pool, *, cron_expr: {
            "ok": True,
            "cron_expr": cron_expr,
            "total": 1,
            "enabled": 1,
            "running_scans": 0,
            "last_status": "",
            "last_scan_at": "",
            "last_scan_id": "",
        },
    )
    monkeypatch.setattr(
        crawler_usecases,
        "query_queue_status",
        lambda pool: {
            "ok": True,
            "jobs": {"pending": 0, "running": 0, "failed": 0, "http_pending": 0, "http_running": 0, "browser_pending": 0, "browser_running": 0},
            "delivery": {"pending": 0, "running": 0, "submitted": 0, "failed": 0},
        },
    )
    monkeypatch.setattr(
        crawler_usecases,
        "build_status_response",
        lambda **kwargs: crawler_usecases._resp_ok({"snapshot": kwargs["config_snapshot"], "subs": kwargs["subscription_status"]}),
    )

    async def _fake_get_pool(_request):
        return object()

    monkeypatch.setattr(crawler_usecases, "_get_pool", _fake_get_pool)

    resp = await uc.status()

    assert resp["ok"] is True
    assert resp["data"]["snapshot"]["crawler_enabled"] is True
    assert resp["data"]["subs"]["total"] == 1


@pytest.mark.asyncio
async def test_status_preserves_degraded_semantics_when_pool_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_db_pool=None)))
    uc = CrawlerAdminUsecase(request)

    monkeypatch.setattr(crawler_usecases, "load_crawler_config_snapshot", lambda: {"crawler_enabled": True, "cron_expr": ""})
    monkeypatch.setattr(crawler_usecases, "query_db_health", lambda snapshot: {"ok": True, "path_masked": "", "path": ""})
    monkeypatch.setattr(crawler_usecases, "query_cd2_health", lambda snapshot, *, db_health: {"cd2_ok": False})
    monkeypatch.setattr(
        crawler_usecases,
        "query_circuit_status",
        lambda: {"rows": [], "hosts": [], "open_hosts": 0, "max_failures": 0, "max_cool_down_left_s": 0.0},
    )
    monkeypatch.setattr(
        crawler_usecases,
        "query_subscription_status",
        lambda pool, *, cron_expr: {
            "ok": True,
            "cron_expr": cron_expr,
            "total": 0,
            "enabled": 0,
            "running_scans": 0,
            "last_status": "",
            "last_scan_at": "",
            "last_scan_id": "",
        },
    )
    monkeypatch.setattr(
        crawler_usecases,
        "query_queue_status",
        lambda pool: {
            "ok": False,
            "jobs": {"pending": 0, "running": 0, "failed": 0, "http_pending": 0, "http_running": 0, "browser_pending": 0, "browser_running": 0},
            "delivery": {"pending": 0, "running": 0, "submitted": 0, "failed": 0},
        },
    )
    monkeypatch.setattr(
        crawler_usecases,
        "build_status_response",
        lambda **_kwargs: crawler_usecases._resp_ok({"crawler": {"enabled": True}, "queue": {"ok": False}}),
    )
    monkeypatch.setattr(
        crawler_usecases,
        "_load_web_access_report",
        lambda _request: {"metrics": {"rows": [], "totals": {}}, "health": [], "sessions": [], "domain_governance": []},
    )

    async def _fake_get_pool(_request):
        raise HTTPException(status_code=503, detail={"error": "crawler DB pool not ready"})

    monkeypatch.setattr(crawler_usecases, "_get_pool", _fake_get_pool)

    resp = await uc.status()

    assert resp["ok"] is True
    assert resp["error"] is None
    assert resp["meta"] == {}
    assert resp["data"]["crawler"]["enabled"] is True
    assert resp["data"]["queue"]["ok"] is False


@pytest.mark.asyncio
async def test_query_cd2_health_suppresses_expected_external_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[str, str]] = []

    class FakeExternalServiceError(ExternalServiceError):
        pass

    class FakeCd2Config:
        def __init__(self, **kwargs) -> None:
            self.kwargs = kwargs

    class FakeCd2Client:
        def __init__(self, _config) -> None:
            pass

        async def verify(self):
            raise FakeExternalServiceError("downstream boom")

    fake_module = types.ModuleType("integrations.cd2_client")
    fake_module.Cd2Client = FakeCd2Client
    fake_module.Cd2Config = FakeCd2Config

    monkeypatch.setitem(sys.modules, "integrations.cd2_client", fake_module)
    monkeypatch.setattr(
        crawler_usecases,
        "suppress",
        lambda *, site, exc, logger, fallback=None: seen.append((site, type(exc).__name__)),
    )

    result = await crawler_usecases.query_cd2_health(
        {
            "enabled_cd2": True,
            "ccfg": SimpleNamespace(deliver_cd2_base_url="http://cd2.local"),
        },
        db_health={"ok": True},
    )

    assert result == {"cd2_ok": False}
    assert seen == [("services/crawler/usecases:query_cd2_health", "FakeExternalServiceError")]


@pytest.mark.asyncio
async def test_query_cd2_health_propagates_unexpected_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeCd2Config:
        def __init__(self, **kwargs) -> None:
            self.kwargs = kwargs

    class FakeCd2Client:
        def __init__(self, _config) -> None:
            pass

        async def verify(self):
            raise RuntimeError("unexpected bug")

    fake_module = types.ModuleType("integrations.cd2_client")
    fake_module.Cd2Client = FakeCd2Client
    fake_module.Cd2Config = FakeCd2Config

    monkeypatch.setitem(sys.modules, "integrations.cd2_client", fake_module)

    with pytest.raises(RuntimeError, match="unexpected bug"):
        await crawler_usecases.query_cd2_health(
            {
                "enabled_cd2": True,
                "ccfg": SimpleNamespace(deliver_cd2_base_url="http://cd2.local"),
            },
            db_health={"ok": True},
        )


def _build_query_service(*, request: Any, parse_item_id=lambda value: int(value), delivery_tasks_table_exists=None) -> CrawlerQueryService:
    async def _default_get_pool(_request: Any) -> Any:
        raise AssertionError("测试需要显式提供 pool")

    async def _default_delivery_tasks_table_exists(_pool: Any) -> bool:
        return False

    return CrawlerQueryService(
        context=CrawlerHandlerContext(
            request=request,
            get_pool=_default_get_pool,
            resp_ok=crawler_usecases._resp_ok,
            resp_err=crawler_usecases._resp_err,
        ),
        parse_item_id=parse_item_id,
        delivery_tasks_table_exists=delivery_tasks_table_exists or _default_delivery_tasks_table_exists,
        parse_items_query=lambda **kwargs: kwargs,
        items_query_error_cls=Exception,
        query_items_page=lambda *_args, **_kwargs: None,
        map_item_row=lambda row: row,
        build_items_response=lambda page, *, query: {"page": page, "query": query},
        utc_now=lambda: datetime(2026, 4, 6, 0, 0, 0),
        logger=SimpleNamespace(
            info=lambda *args, **kwargs: None,
            warn=lambda *args, **kwargs: None,
        ),
    )


def _build_plan_service(
    *,
    request: Any,
    read_overrides=lambda: {},
    write_overrides=lambda _data: None,
    deep_merge=None,
) -> CrawlerPlanService:
    async def _default_get_pool(_request: Any) -> Any:
        raise AssertionError("测试需要显式提供 pool")

    return CrawlerPlanService(
        context=CrawlerHandlerContext(
            request=request,
            get_pool=_default_get_pool,
            resp_ok=crawler_usecases._resp_ok,
            resp_err=crawler_usecases._resp_err,
        ),
        read_overrides=read_overrides,
        write_overrides=write_overrides,
        deep_merge=deep_merge or crawler_admin_runtime_snapshot.deep_merge,
    )


def _bind_service_pool(service: Any, pool: Any) -> None:
    async def _get_pool(_request: Any) -> Any:
        return pool

    object.__setattr__(service.context, "get_pool", _get_pool)


@pytest.mark.asyncio
async def test_plan_service_list_plans_ensures_default_plan_with_default_source(monkeypatch: pytest.MonkeyPatch) -> None:
    import crawler.plans.store as plan_store

    calls: dict[str, Any] = {}

    async def _ensure_default_plan(_pool: Any, *, name: str, defaults: dict[str, Any]) -> None:
        calls["name"] = name
        calls["defaults"] = defaults

    async def _list_plans(_pool: Any) -> list[dict[str, Any]]:
        return [{"id": "plan-1", "name": "默认计划", "sources": ["sehuatang"]}]

    monkeypatch.setattr(plan_store, "ensure_default_plan", _ensure_default_plan)
    monkeypatch.setattr(plan_store, "list_plans", _list_plans)

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    service = _build_plan_service(
        request=request,
        read_overrides=lambda: {
            "crawler": {"sources": []},
            "planner": {},
            "ui": {},
        },
    )
    _bind_service_pool(service, object())

    resp = await service.list_plans()

    assert resp["ok"] is True
    assert resp["error"] is None
    assert resp["data"]["plans"] == [{"id": "plan-1", "name": "默认计划", "sources": ["sehuatang"]}]
    assert resp["data"]["active_plan_id"] is None
    assert calls["name"] == "默认计划"
    assert calls["defaults"]["sources"] == ["sehuatang"]
    assert calls["defaults"]["sections"] == {"sehuatang": []}
    assert calls["defaults"]["discover_mode"] == "stop_tid"
    assert calls["defaults"]["page_limit"] == 9
    assert calls["defaults"]["cron_enabled"] is False
    assert calls["defaults"]["cron_expr"] == "0 3 * * *"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("raw_sources", "expected_sources"),
    [
        ([" t66y ", "1080x", "unknown", " "], ["t66y", "x1080x"]),
        ([" ", ""], ["sehuatang"]),
    ],
)
async def test_plan_service_create_plan_normalizes_sources_and_falls_back(
    monkeypatch: pytest.MonkeyPatch,
    raw_sources: list[str],
    expected_sources: list[str],
) -> None:
    import crawler.plans.store as plan_store

    calls: dict[str, Any] = {}

    async def _create_plan(_pool: Any, **kwargs: Any) -> str:
        calls["payload"] = kwargs
        return "plan-1"

    async def _get_plan(_pool: Any, plan_id: str) -> dict[str, Any]:
        assert plan_id == "plan-1"
        return {"id": plan_id, "name": calls["payload"]["name"], "sources": calls["payload"]["sources"]}

    monkeypatch.setattr(plan_store, "create_plan", _create_plan)
    monkeypatch.setattr(plan_store, "get_plan", _get_plan)

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    service = _build_plan_service(request=request)
    _bind_service_pool(service, object())

    resp = await service.create_plan(body={"name": "计划 A", "sources": raw_sources})

    assert resp["ok"] is True
    assert calls["payload"]["name"] == "计划 A"
    assert calls["payload"]["sources"] == expected_sources
    assert resp["data"]["plan"]["sources"] == expected_sources


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("raw_sources", "expected_sources"),
    [
        ([" t66y ", "1080x", "unknown", " "], ["t66y", "x1080x"]),
        ([" ", ""], ["sehuatang"]),
    ],
)
async def test_plan_service_update_plan_normalizes_sources_and_falls_back(
    monkeypatch: pytest.MonkeyPatch,
    raw_sources: list[str],
    expected_sources: list[str],
) -> None:
    import crawler.plans.store as plan_store

    calls: dict[str, Any] = {}

    async def _update_plan(_pool: Any, plan_id: str, patch: dict[str, Any]) -> None:
        calls["plan_id"] = plan_id
        calls["patch"] = patch

    async def _get_plan(_pool: Any, _plan_id: str) -> dict[str, Any]:
        return {"id": "plan-1", "name": "计划 A", "sources": calls["patch"]["sources"]}

    monkeypatch.setattr(plan_store, "update_plan", _update_plan)
    monkeypatch.setattr(plan_store, "get_plan", _get_plan)

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    service = _build_plan_service(request=request)
    _bind_service_pool(service, object())

    resp = await service.update_plan(plan_id="plan-1", patch={"name": "计划 A", "sources": raw_sources})

    assert resp["ok"] is True
    assert calls["plan_id"] == "plan-1"
    assert calls["patch"]["name"] == "计划 A"
    assert calls["patch"]["sources"] == expected_sources
    assert resp["data"]["plan"]["sources"] == expected_sources


@pytest.mark.asyncio
async def test_plan_service_update_plan_returns_plan_not_found_envelope(monkeypatch: pytest.MonkeyPatch) -> None:
    import crawler.plans.store as plan_store

    async def _update_plan(_pool: Any, _plan_id: str, _patch: dict[str, Any]) -> None:
        return None

    async def _get_plan(_pool: Any, _plan_id: str) -> None:
        return None

    monkeypatch.setattr(plan_store, "update_plan", _update_plan)
    monkeypatch.setattr(plan_store, "get_plan", _get_plan)

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    service = _build_plan_service(request=request)
    _bind_service_pool(service, object())

    resp = await service.update_plan(plan_id="missing-plan", patch={"name": "计划 A"})

    assert resp == crawler_usecases._resp_err("NOT_FOUND", "plan_not_found")


@pytest.mark.asyncio
async def test_plan_service_apply_plan_returns_plan_not_found_envelope(monkeypatch: pytest.MonkeyPatch) -> None:
    import crawler.plans.store as plan_store

    async def _get_plan(_pool: Any, _plan_id: str) -> None:
        return None

    monkeypatch.setattr(plan_store, "get_plan", _get_plan)

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    service = _build_plan_service(request=request)
    _bind_service_pool(service, object())

    resp = await service.apply_plan(plan_id="missing-plan")

    assert resp == crawler_usecases._resp_err("NOT_FOUND", "plan_not_found")


@pytest.mark.asyncio
async def test_plan_service_apply_plan_deep_merges_patch_and_writes_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    import crawler.plans.store as plan_store

    calls: dict[str, Any] = {}
    current_overrides = {
        "planner": {"timezone": "Asia/Shanghai"},
        "ui": {"theme": "light"},
        "keep": {"value": 1},
    }

    async def _get_plan(_pool: Any, plan_id: str) -> dict[str, Any]:
        assert plan_id == "plan-1"
        return {
            "id": "plan-1",
            "name": "夜班计划",
            "sources": ["sehuatang", "t66y", "x1080x"],
            "sections": {
                "sehuatang": ["国产原创"],
                "t66y": ["技术交流"],
                "x1080x": ["无码精选"],
            },
            "discover_mode": "latest",
            "page_limit": 12,
            "cron_enabled": True,
            "cron_expr": "*/15 * * * *",
        }

    def _deep_merge(current: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
        calls["current"] = current
        calls["patch"] = patch
        return crawler_admin_runtime_snapshot.deep_merge(current, patch)

    def _write_overrides(data: dict[str, Any]) -> None:
        calls["written"] = data

    monkeypatch.setattr(plan_store, "get_plan", _get_plan)

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    service = _build_plan_service(
        request=request,
        read_overrides=lambda: current_overrides,
        write_overrides=_write_overrides,
        deep_merge=_deep_merge,
    )
    _bind_service_pool(service, object())

    resp = await service.apply_plan(plan_id="plan-1")

    assert resp == crawler_usecases._resp_ok({"applied": True, "active_plan_id": "plan-1"})
    assert calls["current"] == current_overrides
    assert calls["patch"] == {
        "planner": {"enabled": True, "cron": "*/15 * * * *"},
        "crawler": {"sources": ["sehuatang", "t66y", "x1080x"]},
        "ui": {"active_plan_id": "plan-1"},
        "sehuatang": {
            "sections": ["国产原创"],
            "discover_mode": "latest",
            "page_limit": 12,
        },
        "t66y": {"sections": ["技术交流"]},
        "x1080x": {"sections": ["无码精选"], "page_limit": 12},
    }
    assert calls["written"]["planner"] == {
        "timezone": "Asia/Shanghai",
        "enabled": True,
        "cron": "*/15 * * * *",
    }
    assert calls["written"]["crawler"]["sources"] == ["sehuatang", "t66y", "x1080x"]
    assert calls["written"]["ui"] == {"theme": "light", "active_plan_id": "plan-1"}
    assert calls["written"]["keep"] == {"value": 1}
    assert calls["written"]["sehuatang"] == {
        "sections": ["国产原创"],
        "discover_mode": "latest",
        "page_limit": 12,
    }
    assert calls["written"]["t66y"] == {"sections": ["技术交流"]}
    assert calls["written"]["x1080x"] == {"sections": ["无码精选"], "page_limit": 12}


@pytest.mark.asyncio
async def test_query_service_item_detail_keeps_ok_when_delivery_tasks_query_fails() -> None:
    item_row = {
        "id": "101",
        "item_id": "101",
        "title": "demo",
        "preview_images": "",
    }

    class _Pool:
        async def fetchone_optional(self, *_args: Any) -> dict[str, Any]:
            return item_row

        async def fetchall(self, *_args: Any) -> list[dict[str, Any]]:
            raise RuntimeError("tasks query boom")

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))

    async def _delivery_tasks_table_exists(_pool: Any) -> bool:
        return True

    service = _build_query_service(
        request=request,
        delivery_tasks_table_exists=_delivery_tasks_table_exists,
    )

    async def _get_pool(_request: Any) -> _Pool:
        return _Pool()

    object.__setattr__(service.context, "get_pool", _get_pool)

    resp = await service.item_detail(item_id="101")

    assert resp["ok"] is True
    assert resp["error"] is None
    assert resp["data"]["delivery_tasks"] == []
    assert resp["data"]["status"] == "undelivered"


@pytest.mark.asyncio
async def test_query_service_logs_returns_empty_list_when_tail_raises() -> None:
    class _BrokenRecentLogs:
        def tail(self, _limit: int) -> list[dict[str, Any]]:
            raise RuntimeError("tail boom")

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(recent_logs=_BrokenRecentLogs())))
    service = _build_query_service(request=request)

    resp = await service.logs(limit=20)

    assert resp == crawler_usecases._resp_ok([])
