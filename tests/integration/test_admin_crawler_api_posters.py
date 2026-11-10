from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from admin import routes_crawler_api as crawler_api
from crawler.db.sqlite import create_sqlite_pool, run_ddl
from services.crawler.query_service import build_crawler_query_service
from tests.integration.admin_crawler_api_fixtures import StubUsecase
from tests.integration.admin_crawler_api_fixtures import client as client_fixture
from tests.integration.admin_crawler_api_fixtures import stub_uc as stub_uc_fixture
from tests.integration.test_admin_crawler_api import _ok_data

client = client_fixture
stub_uc = stub_uc_fixture


def _ok_posters(body: dict[str, Any]) -> list[dict[str, Any]]:
    """GET /posters 现返回 {items, total}；取出 items 列表。"""
    data = _ok_data(body)
    if isinstance(data, dict):
        return list(data.get("items") or [])
    return list(data or [])


def test_list_posters_forwards_tid_search_query(client: TestClient, stub_uc: StubUsecase) -> None:
    stub_uc._set("items", {"ok": True, "data": {"rows": []}, "meta": {}, "error": None})

    resp = client.get("/admin/crawler/api/posters?q=3505678")
    assert resp.status_code == 200, resp.text
    _ok_data(resp.json())

    assert stub_uc.calls
    name, kwargs = stub_uc.calls[-1]
    assert name == "items"
    assert kwargs["q"] == "3505678"


def test_list_posters_prefers_article_cover_url_over_preview_images(client: TestClient, stub_uc: StubUsecase) -> None:
    stub_uc._set(
        "items",
        {
            "ok": True,
            "data": {
                "rows": [
                    {
                        "id": "100124",
                        "tid": "100124",
                        "title": "封面优先级测试",
                        "source": "x1080x",
                        "section": "中文字幕",
                        "cover_url": "https://www.hxmmdd.com/pics/off/explicit-cover.jpg",
                        "preview_images": '["https://imgfor80.me/images/fallback_s.jpg"]',
                        "detail_url": "https://example.com/t/100124",
                        "status": "undelivered",
                        "created_at": "2024-08-01 12:34:56",
                    }
                ]
            },
            "meta": {},
            "error": None,
        },
    )

    resp = client.get("/admin/crawler/api/posters")
    assert resp.status_code == 200, resp.text
    poster = _ok_posters(resp.json())[0]
    assert poster["cover"] == "/admin/crawler/api/posters/100124/cover"


def test_list_posters_normalizes_x1080x_legacy_title_link_and_desc(client: TestClient, stub_uc: StubUsecase) -> None:
    detail_url = "https://agaghhh.cc/forum.php?mod=viewthread&tid=1031189"
    archiver_url = "https://agaghhh.cc/forum.php?archiver=1&mod=viewthread&tid=1031189"
    stub_uc._set(
        "items",
        {
            "ok": True,
            "data": {
                "rows": [
                    {
                        "id": "1031189",
                        "tid": "1031189",
                        "title": "x1080x.com's Archiver",
                        "source": "x1080x",
                        "section": "中文字幕",
                        "cover_url": "https://img.example/cover.jpg",
                        "detail_url": "",
                        "status": "undelivered",
                        "created_at": "2026-05-16 12:34:56",
                        "raw": {
                            "summary": "FC2 系列真实简介。",
                            "content": "FC2 系列真实简介。\n第二段补充信息。",
                            "article_identity": {"canonical_detail_url": detail_url},
                            "raw": {
                                "fetch_url": archiver_url,
                                "archiver_url": archiver_url,
                                "fetch_meta": {"challenge_title_after": "FC2-PPV-1234567 系列真实标题"},
                            },
                        },
                    }
                ]
            },
            "meta": {},
            "error": None,
        },
    )

    resp = client.get("/admin/crawler/api/posters")
    assert resp.status_code == 200, resp.text
    poster = _ok_posters(resp.json())[0]
    assert poster["title"] == "FC2-PPV-1234567 系列真实标题"
    assert poster["link"] == detail_url
    assert poster["desc"] == "FC2 系列真实简介。"


def test_list_posters_backfills_x1080x_fields_from_detail_when_list_row_is_legacy(
    client: TestClient,
    stub_uc: StubUsecase,
) -> None:
    detail_url = "https://agaghhh.cc/forum.php?mod=viewthread&tid=1031191"
    archiver_url = "https://agaghhh.cc/forum.php?archiver=1&mod=viewthread&tid=1031191"
    stub_uc._set(
        "items",
        {
            "ok": True,
            "data": {
                "rows": [
                    {
                        "id": "1031191",
                        "tid": "1031191",
                        "title": "x1080x.com's Archiver",
                        "source": "x1080x",
                        "section": "中文字幕",
                        "cover_url": "https://img.example/legacy-cover.jpg",
                        "detail_url": "",
                        "status": "undelivered",
                        "created_at": "2026-05-16 12:45:56",
                    }
                ]
            },
            "meta": {},
            "error": None,
        },
    )
    stub_uc._set(
        "poster_raw_meta",
        {
            "ok": True,
            "data": {
                "1031191": {
                    "summary": "列表详情回填摘要。",
                    "article_identity": {"canonical_detail_url": detail_url},
                    "raw": {
                        "fetch_url": archiver_url,
                        "archiver_url": archiver_url,
                        "fetch_meta": {"challenge_title_after": "ABP-123 真实标题"},
                    },
                },
            },
            "meta": {},
            "error": None,
        },
    )

    resp = client.get("/admin/crawler/api/posters")
    assert resp.status_code == 200, resp.text
    poster = _ok_posters(resp.json())[0]
    assert poster["title"] == "ABP-123 真实标题"
    assert poster["link"] == detail_url
    assert poster["desc"] == "列表详情回填摘要。"
    assert stub_uc.calls[1:] == [("poster_raw_meta", {"item_ids": ["1031191"]})]


def test_list_posters_backfills_a_whole_page_with_one_raw_query(client: TestClient, stub_uc: StubUsecase) -> None:
    """一页里要补的行一次查完，不再每行调一次文章详情（详情还会算候选评分、读第三方资料）。"""
    rows = [
        {"id": "11", "tid": "11", "title": "", "source": "x1080x", "detail_url": "", "created_at": "2026-05-16 12:00:03"},
        {"id": "12", "tid": "12", "title": "已有标题", "source": "sehuatang", "detail_url": "https://example.test/t/12", "created_at": "2026-05-16 12:00:02"},
        {"id": "13", "tid": "13", "title": "T66Y 标题", "source": "t66y", "detail_url": "https://example.test/t/13", "created_at": "2026-05-16 12:00:01"},
    ]
    stub_uc._set("items", {"ok": True, "data": {"rows": rows}, "meta": {}, "error": None})
    raw = {
        "11": {
            "summary": "十一的简介",
            "article_identity": {"canonical_detail_url": "https://example.test/t/11"},
            "raw": {"fetch_meta": {"title": "十一的标题"}},
        },
        "13": json.dumps({"summary": "十三的简介"}, ensure_ascii=False),
    }
    stub_uc._set("poster_raw_meta", {"ok": True, "data": raw, "meta": {}, "error": None})

    resp = client.get("/admin/crawler/api/posters")

    assert resp.status_code == 200, resp.text
    posters = {p["id"]: p for p in _ok_posters(resp.json())}
    assert (posters["11"]["title"], posters["11"]["link"], posters["11"]["desc"]) == ("十一的标题", "https://example.test/t/11", "十一的简介")
    assert (posters["12"]["title"], posters["12"]["desc"]) == ("已有标题", "")
    assert posters["13"]["desc"] == "十三的简介"
    assert stub_uc.calls[1:] == [("poster_raw_meta", {"item_ids": ["11", "13"]})]


def test_list_posters_keeps_list_fields_when_raw_backfill_fails(client: TestClient, stub_uc: StubUsecase) -> None:
    rows = [{"id": "21", "tid": "21", "title": "列表标题", "source": "t66y", "detail_url": "https://example.test/t/21", "created_at": "2026-05-16 12:00:00"}]
    stub_uc._set("items", {"ok": True, "data": {"rows": rows}, "meta": {}, "error": None})
    stub_uc._set("poster_raw_meta", {"ok": False, "data": None, "meta": {}, "error": {"code": "INTERNAL", "message": "boom"}})

    resp = client.get("/admin/crawler/api/posters")

    assert resp.status_code == 200, resp.text
    poster = _ok_posters(resp.json())[0]
    assert (poster["title"], poster["link"], poster["desc"]) == ("列表标题", "https://example.test/t/21", "")


def test_poster_detail_prefers_article_cover_url_over_preview_images(client: TestClient, stub_uc: StubUsecase) -> None:
    stub_uc._set(
        "item_detail",
        {
            "ok": True,
            "data": {
                "id": "100125",
                "tid": "100125",
                "title": "详情封面优先级测试",
                "source": "x1080x",
                "section": "中文字幕",
                "cover_url": "https://www.hxmmdd.com/pics/off/detail-cover.jpg",
                "preview_images": '["https://imgfor80.me/images/detail_s.jpg"]',
                "detail_url": "https://example.com/t/100125",
                "status": "undelivered",
                "created_at": "2024-08-01 12:34:56",
                "raw": json.dumps({}, ensure_ascii=False),
            },
            "meta": {},
            "error": None,
        },
    )

    resp = client.get("/admin/crawler/api/posters/100125")
    assert resp.status_code == 200, resp.text
    poster = _ok_data(resp.json())
    assert poster["cover"] == "/admin/crawler/api/posters/100125/cover"


def test_poster_detail_rank_runs_against_real_sqlite_pool(
    client: TestClient,
    monkeypatch,
    tmp_path: Path,
) -> None:
    async def scenario() -> Any:
        pool = await create_sqlite_pool(str(tmp_path / "rank.sqlite3"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
        await pool.execute(
            """
            INSERT INTO public.article
              (id, tid, source, title, publish_date, magnet, preview_images, detail_url, size, section, number)
            VALUES
              (1, 1001, 'sht', 'SSIS-001 720p', '2026-07-05',
               'magnet:?xt=urn:btih:1111111111111111111111111111111111111111', '[]',
               'https://example.test/t/1', 700, '高清', 'SSIS-001'),
              (2, 1002, 'sht', 'SSIS-001 中文字幕 1080p', '2026-07-05',
               'magnet:?xt=urn:btih:2222222222222222222222222222222222222222', '[]',
               'https://example.test/t/2', 2048, '高清中文字幕', 'SSIS-001')
            """,
        )
        await pool.execute(
            "INSERT INTO public.article_flags (article_id, emby) VALUES ($1, $2)",
            1,
            1,
        )

        async def _get_pool(_request: Any) -> Any:
            return pool

        async def _delivery_tasks_table_exists(_pool: Any) -> bool:
            return True

        query_service = build_crawler_query_service(
            request=None,
            get_pool=_get_pool,
            resp_err=lambda code, message, details=None: {"ok": False, "error": {"code": code, "message": message, "details": details or {}}},
            resp_ok=lambda data=None, meta=None: {"ok": True, "data": data, "meta": meta or {}, "error": None},
            delivery_tasks_table_exists=_delivery_tasks_table_exists,
            utc_now=lambda: datetime.now(timezone.utc),
            parse_item_id=lambda value: int(str(value)),
        )

        class RealUsecase:
            def __init__(self, request: Any) -> None:
                self.request = request

            async def item_detail(self, *, item_id: int | str) -> dict[str, Any]:
                return await query_service.item_detail(request=self.request, item_id=item_id)

        monkeypatch.setattr(crawler_api, "_uc", lambda request: RealUsecase(request))
        try:
            resp = client.get("/admin/crawler/api/posters/1")
            assert resp.status_code == 200, resp.text
            data = _ok_data(resp.json())
            assert data["emby"] is True
            assert data["rank"]["candidates"]
            assert data["rank"]["bestArticleId"] == "2"
        finally:
            await pool.close()

    asyncio.run(scenario())


def test_list_posters_query_matches_normalized_number_against_real_sqlite(
    client: TestClient,
    monkeypatch,
    tmp_path: Path,
) -> None:
    async def scenario() -> Any:
        pool = await create_sqlite_pool(str(tmp_path / "list-number-query.sqlite3"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
        await pool.execute(
            """
            INSERT INTO public.article
              (id, tid, source, title, publish_date, magnet, preview_images, detail_url, size, section, number)
            VALUES (
              1, 1001, 'sht', '完全不含番号的标题', '2026-07-05',
              'magnet:?xt=urn:btih:1111111111111111111111111111111111111111', '[]',
              'https://example.test/t/1', 700, '高清', 'SSIS-001'
            )
            """,
        )

        async def _get_pool(_request: Any) -> Any:
            return pool

        async def _delivery_tasks_table_exists(_pool: Any) -> bool:
            return True

        query_service = build_crawler_query_service(
            request=None,
            get_pool=_get_pool,
            resp_err=lambda code, message, details=None: {"ok": False, "error": {"code": code, "message": message, "details": details or {}}},
            resp_ok=lambda data=None, meta=None: {"ok": True, "data": data, "meta": meta or {}, "error": None},
            delivery_tasks_table_exists=_delivery_tasks_table_exists,
            utc_now=lambda: datetime.now(timezone.utc),
            parse_item_id=lambda value: int(str(value)),
        )

        class RealUsecase:
            def __init__(self, request: Any) -> None:
                self.request = request

            async def items(self, **kwargs: Any) -> dict[str, Any]:
                return await query_service.items(request=self.request, **kwargs)

        monkeypatch.setattr(crawler_api, "_uc", lambda request: RealUsecase(request))
        try:
            resp = client.get("/admin/crawler/api/posters?q=ssis001")
            assert resp.status_code == 200, resp.text
            data = _ok_posters(resp.json())
            assert [poster["number"] for poster in data] == ["SSIS-001"]
        finally:
            await pool.close()

    asyncio.run(scenario())


def test_poster_detail_reads_successful_provider_from_external_meta_chain(
    client: TestClient,
    monkeypatch,
    tmp_path: Path,
) -> None:
    async def scenario() -> None:
        from services.crawler import query_service as query_service_module
        from services.crawler.external_metadata import ExternalMetadata, _write_success

        monkeypatch.setattr(
            query_service_module,
            "build_ui_config",
            lambda: {
                "external_metadata": {
                    "enabled": True,
                    "default_provider": "javdb",
                    "enabled_providers": ["javbus", "javdb"],
                    "ttl_seconds": 604800,
                    "failure_cooldown_seconds": 43200,
                    "rate_limit_window_seconds": 300,
                    "rate_limit_max_requests": 10,
                }
            },
            raising=False,
        )

        pool = await create_sqlite_pool(str(tmp_path / "detail-external-chain.sqlite3"))
        await run_ddl(pool, Path("crawler/db/ddl_sqlite.sql"))
        await pool.execute(
            """
            INSERT INTO public.article
              (id, tid, source, title, publish_date, magnet, preview_images, detail_url, size, section, number)
            VALUES (
              1, 1001, 'sht', 'SSIS-001 720p', '2026-07-05',
              'magnet:?xt=urn:btih:1111111111111111111111111111111111111111', '[]',
              'https://example.test/t/1', 700, '高清', 'SSIS-001'
            )
            """,
        )
        await _write_success(
            pool,
            ExternalMetadata(number="SSIS-001", provider="javbus", title="javbus 成功资料"),
            fetched_at=datetime(2026, 7, 6, tzinfo=timezone.utc),
            expires_at=datetime(2026, 7, 7, tzinfo=timezone.utc),
        )

        async def _get_pool(_request: Any) -> Any:
            return pool

        async def _delivery_tasks_table_exists(_pool: Any) -> bool:
            return False

        query_service = build_crawler_query_service(
            request=None,
            get_pool=_get_pool,
            resp_err=lambda code, message, details=None: {"ok": False, "error": {"code": code, "message": message, "details": details or {}}},
            resp_ok=lambda data=None, meta=None: {"ok": True, "data": data, "meta": meta or {}, "error": None},
            delivery_tasks_table_exists=_delivery_tasks_table_exists,
            utc_now=lambda: datetime(2026, 7, 6, 1, tzinfo=timezone.utc),
            parse_item_id=lambda value: int(str(value)),
        )

        class RealUsecase:
            def __init__(self, request: Any) -> None:
                self.request = request

            async def item_detail(self, *, item_id: int | str) -> dict[str, Any]:
                return await query_service.item_detail(request=self.request, item_id=item_id)

        monkeypatch.setattr(crawler_api, "_uc", lambda request: RealUsecase(request))
        try:
            resp = client.get("/admin/crawler/api/posters/1")
            assert resp.status_code == 200, resp.text
            data = _ok_data(resp.json())
            assert data["externalMeta"]["provider"] == "javbus"
            assert data["externalMeta"]["title"] == "javbus 成功资料"
        finally:
            await pool.close()

    asyncio.run(scenario())
