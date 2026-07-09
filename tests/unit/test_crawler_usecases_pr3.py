from __future__ import annotations

from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from crawler.db.sqlite import create_sqlite_pool, run_ddl
from services.crawler import admin_runtime_snapshot as crawler_admin_runtime_snapshot
from services.crawler import usecases as crawler_usecases
from services.crawler.handler_context import CrawlerHandlerContext
from services.crawler.item_query_handlers import map_item_row, parse_items_query, pick_cover_url
from services.crawler.plan_service import CrawlerPlanService
from services.crawler.query_service import CrawlerQueryService

REPO_ROOT = Path(__file__).resolve().parents[2]
DDL_PATH = REPO_ROOT / "crawler" / "db" / "ddl_sqlite.sql"


def test_crawler_usecases_no_longer_owns_runtime_snapshot_helpers() -> None:
    source = Path("services/crawler/usecases.py").read_text(encoding="utf-8")

    assert "def load_crawler_config_snapshot" not in source
    assert "def query_db_health" not in source
    assert "async def query_cd2_health" not in source
    assert "async def query_circuit_status" not in source
    assert "def _resolve_ui_runtime_boundary" not in source
    assert "globals()." not in source


def test_status_helper_functions_are_removed() -> None:
    helper_names = [
        "load_crawler_config_snapshot",
        "query_db_health",
        "query_cd2_health",
        "query_circuit_status",
    ]
    for helper_name in helper_names:
        assert getattr(crawler_usecases, helper_name, None) is None, helper_name


def test_items_helper_functions_are_removed_from_usecases() -> None:
    helper_names = [
        "parse_items_query",
        "query_items_page",
        "map_item_row",
        "build_items_response",
    ]
    for helper_name in helper_names:
        assert getattr(crawler_usecases, helper_name, None) is None, helper_name


def test_crawler_usecases_removed_from_broad_exception_baseline() -> None:
    baseline = Path("tools/baselines/broad_exception_paths.txt").read_text(encoding="utf-8").splitlines()
    assert "services/crawler/usecases.py::query_cd2_health" not in baseline


def test_parse_items_query_normalizes_values() -> None:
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


def test_parse_items_query_accepts_returned_queued_status() -> None:
    query = parse_items_query(status=" Queued ")

    assert query["status"] == "queued"


def test_map_item_row_builds_cover_and_status() -> None:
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


def test_map_item_row_prefers_explicit_cover_url_over_preview_images() -> None:
    assert callable(map_item_row)

    row = map_item_row(
        {
            "id": "104",
            "cover_url": "https://www.hxmmdd.com/pics/off/explicit.jpg",
            "preview_images": '["https://imgfor80.me/images/demo_s.jpg"]',
            "delivered": 0,
            "failed": 0,
        }
    )

    assert row["cover_url"] == "https://www.hxmmdd.com/pics/off/explicit.jpg"


def test_pick_cover_url_drops_cover_from_gallery_when_no_explicit_cover() -> None:
    # 无显式 cover_url 时，第 0 张被当封面，画廊须剔除它，避免封面与画廊主图重复同一张。
    cover, gallery = pick_cover_url(
        None,
        '["https://img.example/a.jpg","https://img.example/b.jpg","https://img.example/c.jpg"]',
    )

    assert cover == "https://img.example/a.jpg"
    assert gallery == ["https://img.example/b.jpg", "https://img.example/c.jpg"]


def test_pick_cover_url_keeps_full_gallery_when_explicit_cover_differs() -> None:
    # 有显式封面且不在预览列表里：画廊保留全部预览图（无一张与封面重复）。
    cover, gallery = pick_cover_url(
        "https://img.example/cover.jpg",
        '["https://img.example/a.jpg","https://img.example/b.jpg"]',
    )

    assert cover == "https://img.example/cover.jpg"
    assert gallery == ["https://img.example/a.jpg", "https://img.example/b.jpg"]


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
async def test_plan_service_list_plans_uses_runtime_config_when_overrides_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    import crawler.config as crawler_config
    import crawler.plans.store as plan_store

    calls: dict[str, Any] = {}

    async def _ensure_default_plan(_pool: Any, *, name: str, defaults: dict[str, Any]) -> None:
        calls["name"] = name
        calls["defaults"] = defaults

    async def _list_plans(_pool: Any) -> list[dict[str, Any]]:
        return [{"id": "plan-1", "name": "默认计划", "sources": calls["defaults"]["sources"]}]

    monkeypatch.setattr(plan_store, "ensure_default_plan", _ensure_default_plan)
    monkeypatch.setattr(plan_store, "list_plans", _list_plans)
    monkeypatch.setattr(
        crawler_config,
        "load_crawler_config",
        lambda: SimpleNamespace(
            sources=("t66y", "x1080x"),
            sehuatang_sections=("SHT-A",),
            t66y_sections=("T66Y-A", "T66Y-B"),
            x1080x_sections=("X1080-A",),
            sehuatang_discover_mode="by_date",
            sehuatang_page_limit=11,
            planner_enabled=True,
            planner_cron="*/20 * * * *",
        ),
    )

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    service = _build_plan_service(request=request, read_overrides=lambda: {})
    _bind_service_pool(service, object())

    resp = await service.list_plans()

    assert resp["ok"] is True
    assert resp["data"]["plans"] == [{"id": "plan-1", "name": "默认计划", "sources": ["t66y", "x1080x"]}]
    assert calls["name"] == "默认计划"
    assert calls["defaults"]["sources"] == ["t66y", "x1080x"]
    assert calls["defaults"]["sections"] == {
        "t66y": ["T66Y-A", "T66Y-B"],
        "x1080x": ["X1080-A"],
    }
    assert calls["defaults"]["discover_mode"] == "by_date"
    assert calls["defaults"]["page_limit"] == 11
    assert calls["defaults"]["cron_enabled"] is True
    assert calls["defaults"]["cron_expr"] == "*/20 * * * *"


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
async def test_plan_service_create_plan_parses_string_false_flags_as_false(monkeypatch: pytest.MonkeyPatch) -> None:
    import crawler.plans.store as plan_store

    calls: dict[str, Any] = {}

    async def _create_plan(_pool: Any, **kwargs: Any) -> str:
        calls["payload"] = kwargs
        return "plan-1"

    async def _get_plan(_pool: Any, plan_id: str) -> dict[str, Any]:
        return {"id": plan_id, "enabled": calls["payload"]["enabled"], "cron_enabled": calls["payload"]["cron_enabled"]}

    monkeypatch.setattr(plan_store, "create_plan", _create_plan)
    monkeypatch.setattr(plan_store, "get_plan", _get_plan)

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    service = _build_plan_service(request=request)
    _bind_service_pool(service, object())

    resp = await service.create_plan(body={"name": "计划 A", "enabled": "false", "cron_enabled": "false"})

    assert resp["ok"] is True
    assert calls["payload"]["enabled"] is False
    assert calls["payload"]["cron_enabled"] is False
    assert resp["data"]["plan"] == {"id": "plan-1", "enabled": False, "cron_enabled": False}


@pytest.mark.asyncio
async def test_plan_service_create_plan_normalizes_keywords(monkeypatch: pytest.MonkeyPatch) -> None:
    import crawler.plans.store as plan_store

    calls: dict[str, Any] = {}

    async def _create_plan(_pool: Any, **kwargs: Any) -> str:
        calls["payload"] = kwargs
        return "plan-1"

    async def _get_plan(_pool: Any, plan_id: str) -> dict[str, Any]:
        assert plan_id == "plan-1"
        return {
            "id": plan_id,
            "name": calls["payload"]["name"],
            "sources": calls["payload"]["sources"],
            "keywords": calls["payload"]["keywords"],
        }

    monkeypatch.setattr(plan_store, "create_plan", _create_plan)
    monkeypatch.setattr(plan_store, "get_plan", _get_plan)

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    service = _build_plan_service(request=request)
    _bind_service_pool(service, object())

    resp = await service.create_plan(
        body={
            "name": "计划 A",
            "sources": ["sehuatang"],
            "keywords": [" 中字 ", "", "无码", "中字"],
        }
    )

    assert resp["ok"] is True
    assert calls["payload"]["keywords"] == ["中字", "无码"]
    assert resp["data"]["plan"]["keywords"] == ["中字", "无码"]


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
async def test_plan_service_update_plan_normalizes_keywords(monkeypatch: pytest.MonkeyPatch) -> None:
    import crawler.plans.store as plan_store

    calls: dict[str, Any] = {}

    async def _update_plan(_pool: Any, plan_id: str, patch: dict[str, Any]) -> None:
        calls["plan_id"] = plan_id
        calls["patch"] = patch

    async def _get_plan(_pool: Any, _plan_id: str) -> dict[str, Any]:
        return {"id": "plan-1", "name": "计划 A", "keywords": calls["patch"]["keywords"]}

    monkeypatch.setattr(plan_store, "update_plan", _update_plan)
    monkeypatch.setattr(plan_store, "get_plan", _get_plan)

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    service = _build_plan_service(request=request)
    _bind_service_pool(service, object())

    resp = await service.update_plan(
        plan_id="plan-1",
        patch={"keywords": [" 中字 ", "", "无码", "中字"]},
    )

    assert resp["ok"] is True
    assert calls["plan_id"] == "plan-1"
    assert calls["patch"]["keywords"] == ["中字", "无码"]
    assert resp["data"]["plan"]["keywords"] == ["中字", "无码"]


@pytest.mark.asyncio
async def test_plan_service_update_plan_omitting_keywords_does_not_clear_existing_value(monkeypatch: pytest.MonkeyPatch) -> None:
    import crawler.plans.store as plan_store

    calls: dict[str, Any] = {}

    async def _update_plan(_pool: Any, plan_id: str, patch: dict[str, Any]) -> None:
        calls["plan_id"] = plan_id
        calls["patch"] = patch

    async def _get_plan(_pool: Any, _plan_id: str) -> dict[str, Any]:
        return {"id": "plan-1", "name": "计划 A", "keywords": ["保留原值"]}

    monkeypatch.setattr(plan_store, "update_plan", _update_plan)
    monkeypatch.setattr(plan_store, "get_plan", _get_plan)

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    service = _build_plan_service(request=request)
    _bind_service_pool(service, object())

    resp = await service.update_plan(plan_id="plan-1", patch={"name": "计划 B"})

    assert resp["ok"] is True
    assert calls["plan_id"] == "plan-1"
    assert calls["patch"] == {"name": "计划 B"}
    assert "keywords" not in calls["patch"]
    assert resp["data"]["plan"]["keywords"] == ["保留原值"]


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
async def test_query_service_meta_returns_pure_source_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.crawler import query_service

    monkeypatch.setattr(
        query_service,
        "load_crawler_config",
        lambda: SimpleNamespace(
            sources=("x1080x", "sehuatang"),
            sehuatang_sections=("Z区", "A区"),
            sehuatang_page_limit=15,
            sehuatang_discover_mode="by_date",
            t66y_sections=("B区", "A区"),
            x1080x_sections=("中文字幕",),
            x1080x_page_limit=12,
        ),
    )
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    service = _build_query_service(request=request)

    resp = await service.meta()

    assert resp["ok"] is True
    data = resp["data"]
    assert [source["id"] for source in data["sources"]] == ["sehuatang", "t66y", "x1080x"]
    assert data["sections_by_source"]["sehuatang"] == ["Z区", "A区"]
    assert data["sections_by_source"]["t66y"] == ["B区", "A区"]
    assert data["defaults"]["source"] == "x1080x"
    assert data["defaults"]["page_limit"] == 12
    by_source = {source["id"]: source for source in data["sources"]}
    assert by_source["sehuatang"]["max_page_limit"] == 200
    assert by_source["x1080x"]["max_page_limit"] == 200
    assert by_source["t66y"]["supports_page_limit"] is False


@pytest.mark.asyncio
async def test_query_service_items_accepts_cursor_without_keyerror() -> None:
    calls: list[tuple[str, tuple[Any, ...]]] = []

    class _Pool:
        async def fetchall(self, sql: str, *args: Any) -> list[dict[str, Any]]:
            calls.append((sql, args))
            return []

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    service = _build_query_service(request=request)

    async def _get_pool(_request: Any) -> _Pool:
        return _Pool()

    object.__setattr__(service.context, "get_pool", _get_pool)

    resp = await service.items(cursor="2026-05-01T00:00:00+00:00|1")

    assert resp["ok"] is True
    assert resp["error"] is None
    assert resp["data"] == []
    assert calls, "expected query to hit pool"
    sql, args = calls[0]
    assert "(a.created_at, a.id) < ($1, $2)" in sql
    assert "LIMIT $3" in sql
    assert len(args) == 3
    assert int(args[-1]) == 50


@pytest.mark.asyncio
async def test_query_service_items_keeps_explicit_cover_url_from_sqlite(tmp_path: Path) -> None:
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, DDL_PATH)
    await pool.execute(
        """
        INSERT INTO public.article
          (tid, source, title, publish_date, magnet, preview_images, cover_url, detail_url,
           section, category, created_at, updated_at, sub_type, number)
        VALUES
          ($1, $2, $3, $4, $5, $6, $7, $8,
           $9, $10, now(), now(), $11, $12)
        """,
        90001,
        "x1080x",
        "Explicit Cover Row",
        "2026-05-17",
        "magnet:?xt=urn:btih:eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
        '["https://imgfor80.me/images/fallback_s.jpg"]',
        "https://www.hxmmdd.com/pics/off/explicit-cover.jpg",
        "https://example.com/detail/90001",
        "中文字幕",
        "中文字幕",
        "movie",
        "1",
    )

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    service = _build_query_service(request=request)
    _bind_service_pool(service, pool)

    resp = await service.items(source="x1080x")

    assert resp["ok"] is True
    rows = list(resp["data"] or [])
    assert rows
    assert rows[0]["cover_url"] == "https://www.hxmmdd.com/pics/off/explicit-cover.jpg"

    await pool.close()


@pytest.mark.asyncio
async def test_query_service_item_detail_uses_explicit_cover_url_for_preview_gallery(tmp_path: Path) -> None:
    pool = await create_sqlite_pool(str(tmp_path / "crawler.db"))
    await run_ddl(pool, DDL_PATH)
    await pool.execute(
        """
        INSERT INTO public.article
          (tid, source, title, publish_date, magnet, preview_images, cover_url, detail_url,
           section, category, created_at, updated_at, sub_type, number)
        VALUES
          ($1, $2, $3, $4, $5, $6, $7, $8,
           $9, $10, now(), now(), $11, $12)
        """,
        90002,
        "x1080x",
        "Explicit Detail Cover",
        "2026-05-17",
        "magnet:?xt=urn:btih:ffffffffffffffffffffffffffffffffffffffff",
        '["https://www.hxmmdd.com/pics/off/explicit-detail.jpg","https://imgfor80.me/images/detail_s.jpg"]',
        "https://www.hxmmdd.com/pics/off/explicit-detail.jpg",
        "https://example.com/detail/90002",
        "中文字幕",
        "中文字幕",
        "movie",
        "2",
    )

    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace()))
    service = _build_query_service(request=request)
    _bind_service_pool(service, pool)

    resp = await service.item_detail(item_id="1")

    assert resp["ok"] is True
    assert resp["data"]["cover_url"] == "https://www.hxmmdd.com/pics/off/explicit-detail.jpg"
    assert resp["data"]["preview_urls"] == ["https://imgfor80.me/images/detail_s.jpg"]

    await pool.close()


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
async def test_query_service_item_detail_marks_running_task_as_queued() -> None:
    item_row = {
        "id": "101",
        "item_id": "101",
        "title": "demo",
        "preview_images": "",
    }
    task_row = {
        "id": 1,
        "article_id": 101,
        "status": "running",
    }

    class _Pool:
        async def fetchone_optional(self, *_args: Any) -> dict[str, Any]:
            return item_row

        async def fetchall(self, *_args: Any) -> list[dict[str, Any]]:
            return [task_row]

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
    assert resp["data"]["status"] == "queued"
    assert resp["data"]["delivery_tasks"] == [task_row]


@pytest.mark.asyncio
async def test_query_service_item_detail_latest_running_overrides_historical_success() -> None:
    item_row = {
        "id": "101",
        "item_id": "101",
        "title": "demo",
        "preview_images": "",
    }
    latest_running = {
        "id": 2,
        "article_id": 101,
        "status": "running",
    }
    older_success = {
        "id": 1,
        "article_id": 101,
        "status": "success",
    }

    class _Pool:
        async def fetchone_optional(self, *_args: Any) -> dict[str, Any]:
            return item_row

        async def fetchall(self, *_args: Any) -> list[dict[str, Any]]:
            return [latest_running, older_success]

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
    assert resp["data"]["status"] == "queued"
    assert resp["data"]["queued"] is True
    assert resp["data"]["delivered"] is False
    assert resp["data"]["failed"] is False


@pytest.mark.asyncio
async def test_query_service_item_detail_uses_latest_task_for_effective_status() -> None:
    item_row = {
        "id": "101",
        "item_id": "101",
        "title": "demo",
        "preview_images": "",
    }
    latest_failed = {
        "id": 2,
        "article_id": 101,
        "status": "failed",
    }
    older_running = {
        "id": 1,
        "article_id": 101,
        "status": "running",
    }

    class _Pool:
        async def fetchone_optional(self, *_args: Any) -> dict[str, Any]:
            return item_row

        async def fetchall(self, *_args: Any) -> list[dict[str, Any]]:
            return [latest_failed, older_running]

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
    assert resp["data"]["status"] == "failed"
    assert resp["data"]["queued"] is False
    assert resp["data"]["failed"] is True


def test_query_service_no_longer_exposes_legacy_tasks_or_logs_methods() -> None:
    assert not hasattr(CrawlerQueryService, "tasks")
    assert not hasattr(CrawlerQueryService, "logs")
