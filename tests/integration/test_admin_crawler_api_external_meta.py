from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient

from admin import routes_crawler_api as crawler_api
from crawler.db.sqlite import create_sqlite_pool, run_ddl
from tests.integration.test_admin_crawler_api import StubUsecase, _ok_data
from tests.integration.test_admin_crawler_api import client as client_fixture
from tests.integration.test_admin_crawler_api import stub_uc as stub_uc_fixture

client = client_fixture
stub_uc = stub_uc_fixture

_EXPECTED_POSTER_KEYS = {
    "id",
    "tid",
    "title",
    "source",
    "section",
    "cover",
    "status",
    "ts",
    "link",
    "tags",
    "desc",
    "number",
    "emby",
}


def test_to_ms_ts_treats_naive_db_time_as_utc() -> None:
    expected = int(datetime(2026, 5, 1, 18, 38, 17, tzinfo=timezone.utc).timestamp() * 1000)

    assert crawler_api._to_ms_ts("2026-05-01 18:38:17") == expected
    assert crawler_api._to_ms_ts(datetime(2026, 5, 1, 18, 38, 17)) == expected


def test_list_posters_field_set(client: TestClient, stub_uc: StubUsecase) -> None:
    stub_uc._set(
        "items",
        {
            "ok": True,
            "data": {
                "rows": [
                    {
                        "id": "100123",
                        "tid": "100123",
                        "title": "[亚洲无码] 极品[4K]【中字】",
                        "source": "sehuatang",
                        "section": "亚洲无码",
                        "cover_url": "https://example.com/c.jpg",
                        "detail_url": "https://example.com/t/100123",
                        "status": "undelivered",
                        "created_at": "2024-08-01 12:34:56",
                        "number": "SSIS-001",
                        "emby": 1,
                    }
                ]
            },
            "meta": {},
            "error": None,
        },
    )

    resp = client.get("/admin/crawler/api/posters")
    assert resp.status_code == 200, resp.text
    arr = _ok_data(resp.json())
    assert isinstance(arr, list) and arr
    poster = arr[0]
    assert set(poster.keys()) == _EXPECTED_POSTER_KEYS
    assert poster["status"] == "new"  # undelivered -> new
    assert poster["cover"] == "/admin/crawler/api/posters/100123/cover"
    assert poster["link"] == "https://example.com/t/100123"
    assert poster["number"] == "SSIS-001"
    assert poster["emby"] is True
    assert any(t in poster["tags"] for t in ("亚洲无码", "4K", "中字"))
    assert isinstance(poster["ts"], int) and poster["ts"] > 0


def test_poster_detail_keeps_actions_and_exposes_number_emby_rank(client: TestClient, stub_uc: StubUsecase) -> None:
    stub_uc._set(
        "item_detail",
        {
            "ok": True,
            "data": {
                "id": "123",
                "tid": "123",
                "title": "SSIS-001 中文字幕 1080p",
                "source": "sht",
                "section": "高清中文字幕",
                "detail_url": "https://example.test/t/123",
                "status": "undelivered",
                "created_at": "2026-07-05 10:00:00",
                "number": "SSIS-001",
                "emby": 0,
                "preview_urls": ["https://img.example/1.jpg"],
                "delivery_tasks": [{"id": "internal-task"}],
                "rank": {
                    "group_key": "n:ssis-001",
                    "best_article_id": "456",
                    "candidates": [{"article_id": "456", "score": 86.0}],
                },
            },
            "meta": {},
            "error": None,
        },
    )

    resp = client.get("/admin/crawler/api/posters/123")
    data = _ok_data(resp.json())

    assert data["link"] == "https://example.test/t/123"
    assert data["status"] == "new"
    assert data["previewUrls"] == ["https://img.example/1.jpg"]
    assert data["number"] == "SSIS-001"
    assert data["emby"] is False
    assert data["rank"]["bestArticleId"] == "456"
    assert "deliveryTasks" not in data


def test_poster_detail_maps_external_meta_to_camel_case(client: TestClient, stub_uc: StubUsecase) -> None:
    stub_uc._set(
        "item_detail",
        {
            "ok": True,
            "data": {
                "id": "123",
                "tid": "123",
                "title": "SSIS-001",
                "source": "sht",
                "section": "高清中文字幕",
                "detail_url": "https://example.test/t/123",
                "status": "undelivered",
                "created_at": "2026-07-05 10:00:00",
                "number": "SSIS-001",
                "external_meta": {
                    "status": "fresh",
                    "provider": "javdb",
                    "title": "第三方标题",
                    "release_date": "2024-01-01",
                    "studio": "片商",
                    "actors": ["演员A"],
                    "tags": ["高清"],
                    "cover_url": "https://img.example/cover.jpg",
                    "summary": "剧情简介",
                    "rating": 8.6,
                    "preview_urls": ["https://img.example/1.jpg"],
                    "provider_url": "https://javdb.example/v/ssis001",
                    "fetched_at": "2026-07-05T10:00:00Z",
                    "expires_at": "2026-07-12T10:00:00Z",
                    "error_message": "",
                    "last_refresh_error": "",
                    "sample_video_url": "https://video.example/sample.mp4",
                },
            },
            "meta": {},
            "error": None,
        },
    )

    resp = client.get("/admin/crawler/api/posters/123")
    data = _ok_data(resp.json())

    assert data["externalMeta"] == {
        "status": "fresh",
        "provider": "javdb",
        "title": "第三方标题",
        "releaseDate": "2024-01-01",
        "studio": "片商",
        "actors": ["演员A"],
        "tags": ["高清"],
        "coverUrl": "https://img.example/cover.jpg",
        "summary": "剧情简介",
        "rating": 8.6,
        "previewUrls": ["https://img.example/1.jpg"],
        "providerUrl": "https://javdb.example/v/ssis001",
        "fetchedAt": "2026-07-05T10:00:00Z",
        "expiresAt": "2026-07-12T10:00:00Z",
        "errorMessage": "",
        "lastRefreshError": "",
        "sampleVideoUrl": "https://video.example/sample.mp4",
    }


def test_poster_external_meta_missing_number_returns_envelope(client: TestClient, stub_uc: StubUsecase) -> None:
    stub_uc._set(
        "item_detail",
        {
            "ok": True,
            "data": {
                "id": "123",
                "tid": "123",
                "title": "无番号标题",
                "source": "sht",
                "status": "undelivered",
                "number": "",
            },
            "meta": {},
            "error": None,
        },
    )

    resp = client.post("/admin/crawler/api/posters/123/external-meta/refresh")

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["success"] is False
    assert body["error"]["code"] == "MISSING_NUMBER"


def test_poster_external_meta_provider_failure_returns_success_envelope(
    client: TestClient,
    stub_uc: StubUsecase,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Any,
) -> None:
    async def setup_pool():
        pool = await create_sqlite_pool(str(tmp_path / "external-meta.db"))
        await run_ddl(pool, "crawler/db/ddl_sqlite.sql")
        return pool

    pool = asyncio.run(setup_pool())
    client.app.state.crawler_db_pool = pool
    stub_uc._set(
        "item_detail",
        {
            "ok": True,
            "data": {
                "id": "123",
                "tid": "123",
                "title": "SSIS-001",
                "source": "sht",
                "status": "undelivered",
                "number": "SSIS-001",
            },
            "meta": {},
            "error": None,
        },
    )

    async def failing_fetcher(_number: str, provider: str = "javdb") -> Any:
        raise RuntimeError(f"{provider} timeout")

    monkeypatch.setattr(crawler_api, "_external_meta_fetcher_for", lambda _provider: failing_fetcher, raising=False)
    try:
        resp = client.post("/admin/crawler/api/posters/123/external-meta/refresh")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["success"] is True
        assert body["data"]["externalMeta"]["status"] == "failed"
        assert body["data"]["externalMeta"]["errorMessage"] == "javdb timeout"
    finally:
        asyncio.run(pool.close())


def test_poster_external_meta_refresh_success_returns_fresh_external_meta(
    client: TestClient,
    stub_uc: StubUsecase,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Any,
) -> None:
    async def setup_pool():
        pool = await create_sqlite_pool(str(tmp_path / "external-meta-success.db"))
        await run_ddl(pool, "crawler/db/ddl_sqlite.sql")
        return pool

    pool = asyncio.run(setup_pool())
    client.app.state.crawler_db_pool = pool
    stub_uc._set(
        "item_detail",
        {
            "ok": True,
            "data": {
                "id": "123",
                "tid": "123",
                "title": "SSIS-001",
                "source": "sht",
                "status": "undelivered",
                "number": "SSIS-001",
            },
            "meta": {},
            "error": None,
        },
    )

    async def success_fetcher(number: str, provider: str = "javdb") -> dict[str, Any]:
        return {
            "number": number,
            "provider": provider,
            "title": "第三方刷新标题",
            "releaseDate": "2024-01-02",
            "studio": "片商",
            "actors": ["演员A"],
            "tags": ["高清"],
            "coverUrl": "https://img.example/cover.jpg",
            "previewUrls": ["https://img.example/1.jpg"],
            "providerUrl": "https://javdb.example/v/ssis001",
            "sampleVideoUrl": "https://video.example/sample.mp4",
        }

    monkeypatch.setattr(crawler_api, "_external_meta_fetcher_for", lambda _provider: success_fetcher, raising=False)
    try:
        resp = client.post("/admin/crawler/api/posters/123/external-meta/refresh")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        external_meta = body["data"]["externalMeta"]
        assert body["success"] is True
        assert external_meta["status"] == "fresh"
        assert external_meta["provider"] == "javdb"
        assert external_meta["title"] == "第三方刷新标题"
        assert external_meta["releaseDate"] == "2024-01-02"
        assert external_meta["actors"] == ["演员A"]
        assert external_meta["providerUrl"] == "https://javdb.example/v/ssis001"
        assert external_meta["sampleVideoUrl"] == "https://video.example/sample.mp4"
    finally:
        asyncio.run(pool.close())
