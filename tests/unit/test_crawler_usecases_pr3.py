from __future__ import annotations

import sys
import types
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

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
