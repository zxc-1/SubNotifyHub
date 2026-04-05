from __future__ import annotations

import importlib
import sys
import types
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from core.exceptions.base import ExternalServiceError
from services.crawler import usecases as crawler_usecases
from services.crawler.usecases import CrawlerAdminUsecase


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
async def test_status_delegates_to_typed_status_service(monkeypatch: pytest.MonkeyPatch) -> None:
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    uc = CrawlerAdminUsecase(request)
    expected = crawler_usecases._resp_ok({"delegated": True})
    seen: dict[str, object] = {}

    class FakeStatusService:
        async def status(self, *, request) -> dict[str, object]:
            seen["request"] = request
            return expected

    monkeypatch.setattr(CrawlerAdminUsecase, "_status_service", lambda self: FakeStatusService(), raising=False)

    resp = await uc.status()

    assert resp == expected
    assert seen["request"] is request


@pytest.mark.asyncio
async def test_status_service_keeps_status_json_shape() -> None:
    service_cls = getattr(crawler_usecases, "CrawlerStatusService", None)
    assert callable(service_cls)

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    seen: dict[str, object] = {}

    def _load_config_snapshot() -> dict[str, object]:
        return {
            "crawler_enabled": True,
            "cron_enabled": True,
            "cron_expr": "*/5 * * * *",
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
        }

    def _query_db_health(snapshot: dict[str, object]) -> dict[str, object]:
        seen["db_snapshot"] = snapshot
        return {"ok": True, "path_masked": "/tmp/crawler.db", "path": "/tmp/crawler.db"}

    async def _fake_get_pool(req) -> object:
        seen["pool_request"] = req
        return "pool-1"

    def _load_web_access_report(req) -> dict[str, object]:
        seen["web_access_request"] = req
        return {
            "metrics": {"rows": [{"source": "x1080x"}], "totals": {"all": 1}},
            "health": [{"mode": "stealth"}],
            "sessions": [{"session_key": "x1080x:agaghhh.cc"}],
            "domain_governance": [{"name": "x1080x-default"}],
        }

    async def _query_cd2_health(snapshot: dict[str, object], *, db_health: dict[str, object]) -> dict[str, object]:
        seen["cd2_snapshot"] = snapshot
        seen["cd2_db_health"] = db_health
        return {"cd2_ok": False}

    async def _query_circuit_status() -> dict[str, object]:
        return {
            "rows": [{"key": "k", "host": "h", "fails": 3, "is_open": True, "cool_down_left_s": 2.5}],
            "hosts": [{"key": "k", "host": "h", "fails": 3, "is_open": True, "cool_down_left_s": 2.5}],
            "open_hosts": 1,
            "max_failures": 3,
            "max_cool_down_left_s": 2.5,
        }

    async def _query_subscription_status(pool, *, cron_expr: str) -> dict[str, object]:
        seen["subs_pool"] = pool
        seen["subs_cron_expr"] = cron_expr
        return {
            "ok": True,
            "total": 4,
            "enabled": 3,
            "running_scans": 1,
            "last_status": "success",
            "last_scan_at": "",
            "last_scan_id": "",
            "cron_expr": cron_expr,
        }

    async def _query_queue_status(pool) -> dict[str, object]:
        seen["queue_pool"] = pool
        return {
            "ok": True,
            "jobs": {
                "pending": 2,
                "running": 0,
                "failed": 0,
                "http_pending": 2,
                "http_running": 0,
                "browser_pending": 0,
                "browser_running": 0,
            },
            "delivery": {"pending": 0, "running": 0, "submitted": 0, "failed": 0},
        }

    service = service_cls(
        load_crawler_config_snapshot=_load_config_snapshot,
        query_db_health=_query_db_health,
        get_pool=_fake_get_pool,
        load_web_access_report=_load_web_access_report,
        query_cd2_health=_query_cd2_health,
        query_circuit_status=_query_circuit_status,
        query_subscription_status=_query_subscription_status,
        query_queue_status=_query_queue_status,
        build_status_response=crawler_usecases.build_status_response,
    )

    resp = await service.status(request=request)

    assert seen["db_snapshot"]["crawler_enabled"] is True
    assert seen["pool_request"] is request
    assert seen["web_access_request"] is request
    assert seen["subs_pool"] == "pool-1"
    assert seen["queue_pool"] == "pool-1"
    assert seen["subs_cron_expr"] == "*/5 * * * *"
    assert resp["ok"] is True
    data = resp["data"]
    assert data["crawler"]["enabled"] is True
    assert data["db"]["path_masked"] == "/tmp/crawler.db"
    assert data["deliver"]["to115"] is True
    assert data["web_access"]["browser_type"] == "firefox"
    assert data["web_access"]["metrics"]["rows"][0]["source"] == "x1080x"
    assert data["subs"]["running_scans"] == 1
    assert data["queue"]["jobs"]["http_pending"] == 2
    assert data["circuit"]["stats"]["open_hosts"] == 1


@pytest.mark.asyncio
async def test_query_service_keeps_items_json_shape() -> None:
    service_cls = getattr(crawler_usecases, "CrawlerQueryService", None)
    assert callable(service_cls)

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    seen: dict[str, object] = {}
    stamps = iter([datetime(2026, 3, 22, 12, 0, 0), datetime(2026, 3, 22, 12, 0, 1)])

    async def _fake_get_pool(req) -> object:
        seen["pool_request"] = req
        return "pool-1"

    async def _delivery_tasks_table_exists(pool) -> bool:
        seen["tasks_pool"] = pool
        return True

    def _parse_items_query(**kwargs) -> dict[str, object]:
        seen["query_input"] = kwargs
        return {
            "limit": kwargs["limit"],
            "offset": kwargs["offset"],
            "cursor": kwargs["cursor"],
            "cursor_time": None,
            "cursor_tid": None,
            "q": str(kwargs["q"]).strip(),
            "source": kwargs["source"],
            "section": kwargs["section"],
            "status": kwargs["status"],
            "range": kwargs["range"],
            "sort": kwargs["sort"],
        }

    async def _query_items_page(pool, *, query: dict[str, object], has_tasks: bool) -> dict[str, object]:
        seen["query_pool"] = pool
        seen["query"] = query
        seen["has_tasks"] = has_tasks
        return {
            "rows": [
                {
                    "id": "101",
                    "title": "演示条目",
                    "preview_images": "https://img.example/a.jpg,https://img.example/b.jpg",
                    "delivered": 1,
                    "failed": 0,
                }
            ],
            "sources": ["sehuatang"],
            "sections": ["高清"],
            "next_cursor": "cursor-1",
        }

    def _map_item_row(row: dict[str, object]) -> dict[str, object]:
        seen["mapped_row_input"] = dict(row)
        return {
            **row,
            "cover_url": "https://img.example/a.jpg",
            "delivered": True,
            "failed": False,
            "status": "delivered",
        }

    def _build_items_response(page: dict[str, object], *, query: dict[str, object]) -> dict[str, object]:
        seen["response_page"] = page
        seen["response_query"] = query
        return crawler_usecases._resp_ok(
            page["rows"],
            meta={
                "sources": page["sources"],
                "sections": page["sections"],
                "next_cursor": page["next_cursor"],
                "range": query["range"],
                "sort": query["sort"],
            },
        )

    service = service_cls(
        get_pool=_fake_get_pool,
        resp_err=crawler_usecases._resp_err,
        delivery_tasks_table_exists=_delivery_tasks_table_exists,
        parse_items_query=_parse_items_query,
        items_query_error_cls=crawler_usecases.ItemsQueryError,
        query_items_page=_query_items_page,
        map_item_row=_map_item_row,
        build_items_response=_build_items_response,
        utc_now=lambda: next(stamps),
    )

    resp = await service.items(
        request=request,
        limit=10,
        offset=3,
        cursor="cursor-0",
        q=" hello ",
        source="sehuatang",
        section="高清",
        status="delivered",
        range="7d",
        sort="oldest",
    )

    assert seen["pool_request"] is request
    assert seen["tasks_pool"] == "pool-1"
    assert seen["query_pool"] == "pool-1"
    assert seen["has_tasks"] is True
    assert seen["query_input"] == {
        "limit": 10,
        "offset": 3,
        "cursor": "cursor-0",
        "q": " hello ",
        "source": "sehuatang",
        "section": "高清",
        "status": "delivered",
        "range": "7d",
        "sort": "oldest",
    }
    assert seen["mapped_row_input"]["id"] == "101"
    assert seen["response_query"]["range"] == "7d"
    assert resp["ok"] is True
    assert resp["data"][0]["cover_url"] == "https://img.example/a.jpg"
    assert resp["data"][0]["status"] == "delivered"
    assert resp["meta"] == {
        "sources": ["sehuatang"],
        "sections": ["高清"],
        "next_cursor": "cursor-1",
        "range": "7d",
        "sort": "oldest",
    }


@pytest.mark.asyncio
async def test_query_service_parse_error_keeps_failure_contract() -> None:
    service_cls = getattr(crawler_usecases, "CrawlerQueryService", None)
    assert callable(service_cls)

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    seen = {"get_pool": 0, "tasks_exists": 0, "query_items_page": 0}

    async def _fake_get_pool(_request) -> object:
        seen["get_pool"] += 1
        return "pool-1"

    async def _delivery_tasks_table_exists(_pool) -> bool:
        seen["tasks_exists"] += 1
        return True

    def _parse_items_query(**_kwargs):
        raise crawler_usecases.ItemsQueryError("range must be one of all/24h/7d", field="range", value="bad")

    async def _query_items_page(_pool, *, query, has_tasks: bool) -> dict[str, object]:
        seen["query_items_page"] += 1
        return {"rows": [], "sources": [], "sections": [], "next_cursor": ""}

    service = service_cls(
        get_pool=_fake_get_pool,
        resp_err=crawler_usecases._resp_err,
        delivery_tasks_table_exists=_delivery_tasks_table_exists,
        parse_items_query=_parse_items_query,
        items_query_error_cls=crawler_usecases.ItemsQueryError,
        query_items_page=_query_items_page,
        map_item_row=lambda row: row,
        build_items_response=lambda page, *, query: crawler_usecases._resp_ok(page["rows"], meta={"range": query["range"]}),
        utc_now=lambda: datetime(2026, 3, 22, 12, 0, 0),
    )

    resp = await service.items(request=request, range="bad")

    assert resp["ok"] is False
    assert resp["error"] == {
        "code": "INVALID_PARAM",
        "message": "range must be one of all/24h/7d",
        "details": {"range": "bad"},
    }
    assert seen == {"get_pool": 0, "tasks_exists": 0, "query_items_page": 0}


def test_usecase_query_service_uses_shared_factory(monkeypatch: pytest.MonkeyPatch) -> None:
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    uc = CrawlerAdminUsecase(request)
    marker = object()
    seen: dict[str, object] = {}

    def _fake_factory(**kwargs):
        seen.update(kwargs)
        return marker

    monkeypatch.setattr(crawler_usecases.crawler_query_service, "build_crawler_query_service", _fake_factory)

    service = uc._query_service()

    assert service is marker
    assert seen["get_pool"] is crawler_usecases._get_pool
    assert seen["resp_err"] is crawler_usecases._resp_err
    assert seen["parse_items_query"] is crawler_usecases.parse_items_query
    assert seen["query_items_page"] is crawler_usecases.query_items_page
    assert seen["map_item_row"] is crawler_usecases.map_item_row
    assert seen["build_items_response"] is crawler_usecases.build_items_response
    assert seen["utc_now"] is crawler_usecases.utc_now
    assert seen["items_query_error_cls"] is crawler_usecases.ItemsQueryError
    assert callable(seen["delivery_tasks_table_exists"])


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


def _runtime_bootstrap_module():
    return importlib.import_module("services.crawler.runtime_bootstrap")


@pytest.mark.asyncio
async def test_runtime_bootstrap_returns_cached_pool_without_reinitializing() -> None:
    runtime_bootstrap = _runtime_bootstrap_module()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(crawler_db_pool="pool-1")))
    seen = {"load_config": 0, "create_pool": 0, "run_ddl": 0}

    def _load_crawler_config():
        seen["load_config"] += 1
        raise AssertionError("cached pool should bypass config loading")

    async def _create_sqlite_pool(_db_path: str, *, min_size: int, max_size: int) -> object:
        seen["create_pool"] += 1
        raise AssertionError("cached pool should bypass pool creation")

    async def _run_ddl(_pool: object, _ddl_path: Path) -> None:
        seen["run_ddl"] += 1
        raise AssertionError("cached pool should bypass ddl init")

    bootstrap = runtime_bootstrap.CrawlerRuntimeBootstrap(
        load_crawler_config=_load_crawler_config,
        get_settings=lambda: SimpleNamespace(APP_ROLE="worker"),
        sqlite_unavailable_error_cls=RuntimeError,
        create_sqlite_pool=_create_sqlite_pool,
        run_ddl=_run_ddl,
        warn=lambda message, **kwargs: None,
        ddl_path=Path("/tmp/crawler-ddl.sql"),
    )

    pool = await bootstrap.get_pool(request=request)

    assert pool == "pool-1"
    assert seen == {"load_config": 0, "create_pool": 0, "run_ddl": 0}


@pytest.mark.asyncio
async def test_runtime_bootstrap_lazy_init_runs_ddl_and_caches_pool() -> None:
    runtime_bootstrap = _runtime_bootstrap_module()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    created_pool = object()
    seen: dict[str, object] = {}

    async def _create_sqlite_pool(db_path: str, *, min_size: int, max_size: int) -> object:
        seen["create_pool"] = (db_path, min_size, max_size)
        return created_pool

    async def _run_ddl(pool: object, ddl_path: Path) -> None:
        seen["run_ddl"] = (pool, ddl_path)

    bootstrap = runtime_bootstrap.CrawlerRuntimeBootstrap(
        load_crawler_config=lambda: SimpleNamespace(db_path="/tmp/crawler.db", enabled=True),
        get_settings=lambda: SimpleNamespace(APP_ROLE="worker"),
        sqlite_unavailable_error_cls=RuntimeError,
        create_sqlite_pool=_create_sqlite_pool,
        run_ddl=_run_ddl,
        warn=lambda message, **kwargs: None,
        ddl_path=Path("/tmp/crawler-ddl.sql"),
    )

    pool = await bootstrap.get_pool(request=request)

    assert pool is created_pool
    assert request.app.state.crawler_db_pool is created_pool
    assert seen["create_pool"] == ("/tmp/crawler.db", 1, 4)
    assert seen["run_ddl"] == (created_pool, Path("/tmp/crawler-ddl.sql"))


@pytest.mark.asyncio
async def test_runtime_bootstrap_warns_on_ddl_failure_but_keeps_pool() -> None:
    runtime_bootstrap = _runtime_bootstrap_module()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    created_pool = object()
    warnings: list[tuple[str, dict[str, object]]] = []

    async def _create_sqlite_pool(_db_path: str, *, min_size: int, max_size: int) -> object:
        return created_pool

    async def _run_ddl(_pool: object, _ddl_path: Path) -> None:
        raise RuntimeError("ddl boom")

    bootstrap = runtime_bootstrap.CrawlerRuntimeBootstrap(
        load_crawler_config=lambda: SimpleNamespace(db_path="/tmp/crawler.db", enabled=True),
        get_settings=lambda: SimpleNamespace(APP_ROLE="worker"),
        sqlite_unavailable_error_cls=RuntimeError,
        create_sqlite_pool=_create_sqlite_pool,
        run_ddl=_run_ddl,
        warn=lambda message, **kwargs: warnings.append((message, kwargs)),
        ddl_path=Path("/tmp/crawler-ddl.sql"),
    )

    pool = await bootstrap.get_pool(request=request)

    assert pool is created_pool
    assert request.app.state.crawler_db_pool is created_pool
    assert len(warnings) == 1
    assert "DDL 初始化失败" in warnings[0][0]
    assert warnings[0][1]["建议"] == "若需要订阅/投递/任务功能，请确保 SQLite 数据目录可写。"
    assert isinstance(warnings[0][1]["exc"], RuntimeError)


@pytest.mark.asyncio
async def test_runtime_bootstrap_raises_neutral_not_ready_error_with_hint() -> None:
    runtime_bootstrap = _runtime_bootstrap_module()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    seen = {"create_pool": 0}

    async def _create_sqlite_pool(_db_path: str, *, min_size: int, max_size: int) -> object:
        seen["create_pool"] += 1
        return object()

    bootstrap = runtime_bootstrap.CrawlerRuntimeBootstrap(
        load_crawler_config=lambda: SimpleNamespace(db_path="", enabled=False),
        get_settings=lambda: SimpleNamespace(APP_ROLE="api"),
        sqlite_unavailable_error_cls=RuntimeError,
        create_sqlite_pool=_create_sqlite_pool,
        run_ddl=lambda pool, ddl_path: None,
        warn=lambda message, **kwargs: None,
        ddl_path=Path("/tmp/crawler-ddl.sql"),
    )

    with pytest.raises(runtime_bootstrap.CrawlerRuntimeNotReadyError) as ei:
        await bootstrap.get_pool(request=request)

    assert seen["create_pool"] == 0
    assert ei.value.hint["APP_ROLE"] == "api"
    assert ei.value.hint["CRAWLER_ENABLED"] is False
    assert ei.value.hint["CRAWLER_DB_PATH_set"] is False
    assert "tip" in ei.value.hint


@pytest.mark.asyncio
async def test_get_pool_maps_runtime_not_ready_to_http_503(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime_bootstrap = _runtime_bootstrap_module()
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    seen = {"builder": 0, "bootstrap": 0}

    class FakeBootstrap:
        async def get_pool(self, *, request) -> object:
            seen["bootstrap"] += 1
            raise runtime_bootstrap.CrawlerRuntimeNotReadyError(
                hint={"APP_ROLE": "api", "CRAWLER_ENABLED": False, "CRAWLER_DB_PATH_set": False, "tip": "check db path"}
            )

    monkeypatch.setattr(
        crawler_usecases,
        "crawler_runtime_bootstrap",
        SimpleNamespace(
            build_crawler_runtime_bootstrap=lambda: seen.__setitem__("builder", seen["builder"] + 1) or FakeBootstrap(),
            CrawlerRuntimeNotReadyError=runtime_bootstrap.CrawlerRuntimeNotReadyError,
        ),
        raising=False,
    )

    with pytest.raises(HTTPException) as ei:
        await crawler_usecases._get_pool(request)

    assert seen == {"builder": 1, "bootstrap": 1}
    assert ei.value.status_code == 503
    assert ei.value.detail["error"] == "crawler DB pool not ready"
    assert ei.value.detail["hint"]["tip"] == "check db path"
