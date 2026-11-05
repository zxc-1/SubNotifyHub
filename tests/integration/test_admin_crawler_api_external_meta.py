from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient

from admin import routes_crawler_api as crawler_api
from crawler.db.sqlite import create_sqlite_pool, run_ddl
from tests.integration.admin_crawler_api_fixtures import StubUsecase
from tests.integration.admin_crawler_api_fixtures import client as client_fixture
from tests.integration.admin_crawler_api_fixtures import stub_uc as stub_uc_fixture
from tests.integration.test_admin_crawler_api import _ok_data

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
    data = _ok_data(resp.json())
    arr = data.get("items") if isinstance(data, dict) else data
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
    assert data["previewUrls"] == ["/admin/crawler/api/posters/123/preview?u=https%3A%2F%2Fimg.example%2F1.jpg"]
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
                    "runtime": "171分鐘",
                    "director": "导演A",
                    "studio": "片商",
                    "label": "发行商A",
                    "series": "系列A",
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
        "runtime": "171分鐘",
        "director": "导演A",
        "studio": "片商",
        "label": "发行商A",
        "series": "系列A",
        "actors": ["演员A"],
        "tags": ["高清"],
        "coverUrl": "https://img.example/cover.jpg",
        "summary": "剧情简介",
        "rating": 8.6,
        "previewUrls": ["/admin/crawler/api/posters/123/preview?u=https%3A%2F%2Fimg.example%2F1.jpg"],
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
        # 默认链路现为 (javbus, javdb)：无盾的 javbus 优先且先成功，故 provider=javbus。
        assert external_meta["provider"] == "javbus"
        assert external_meta["title"] == "第三方刷新标题"
        assert external_meta["releaseDate"] == "2024-01-02"
        assert external_meta["actors"] == ["演员A"]
        assert external_meta["providerUrl"] == "https://javdb.example/v/ssis001"
        assert external_meta["sampleVideoUrl"] == "https://video.example/sample.mp4"
    finally:
        asyncio.run(pool.close())


def test_poster_external_meta_unknown_provider_is_guarded_without_fetcher(
    client: TestClient,
    stub_uc: StubUsecase,
    tmp_path: Any,
) -> None:
    async def setup_pool():
        pool = await create_sqlite_pool(str(tmp_path / "external-meta-unknown-provider.db"))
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

    try:
        resp = client.post("/admin/crawler/api/posters/123/external-meta/refresh?provider=bogus")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["success"] is True
        external_meta = body["data"]["externalMeta"]
        assert external_meta["status"] == "failed"
        assert external_meta["errorMessage"] == "UNSUPPORTED_EXTERNAL_META_PROVIDER"
        row = asyncio.run(pool.fetchone_optional("SELECT * FROM crawler.external_metadata_cache WHERE provider=$1 AND number=$2", "bogus", "SSIS-001"))
        assert row is None
    finally:
        asyncio.run(pool.close())


def test_settings_get_and_update_external_metadata_contract(client: TestClient, stub_uc: StubUsecase) -> None:
    stub_uc._set(
        "config_get",
        {
            "ok": True,
            "data": {},
            "meta": {},
            "error": None,
        },
    )
    stub_uc._set(
        "config_update",
        {
            "ok": True,
            "data": {
                "external_metadata": {
                    "enabled": True,
                    "default_provider": "javdb",
                    "enabled_providers": ["javdb"],
                    "ttl_seconds": 2592000,
                    "failure_cooldown_seconds": 300,
                    "rate_limit_window_seconds": 60,
                    "rate_limit_max_requests": 100,
                }
            },
            "meta": {},
            "error": None,
        },
    )

    resp = client.get("/admin/crawler/api/settings")
    assert resp.status_code == 200, resp.text
    data = _ok_data(resp.json())
    assert data["externalMetadata"] == {
        "enabled": True,
        "defaultProvider": "javdb",
        "enabledProviders": ["avwiki", "javbus", "fc2", "javdb"],
        "ttlSeconds": 604800,
        "failureCooldownSeconds": 43200,
        "rateLimitWindowSeconds": 300,
        "rateLimitMaxRequests": 10,
    }

    resp = client.post(
        "/admin/crawler/api/settings",
        json={
            "externalMetadata": {
                "enabled": True,
                "defaultProvider": "bogus",
                "enabledProviders": ["bogus"],
                "ttlSeconds": 99999999,
                "failureCooldownSeconds": 1,
                "rateLimitWindowSeconds": 1,
                "rateLimitMaxRequests": 999,
            }
        },
    )
    assert resp.status_code == 200, resp.text
    data = _ok_data(resp.json())
    assert data["externalMetadata"] == {
        "enabled": True,
        "defaultProvider": "javdb",
        "enabledProviders": ["javdb"],
        "ttlSeconds": 2592000,
        "failureCooldownSeconds": 300,
        "rateLimitWindowSeconds": 60,
        "rateLimitMaxRequests": 100,
    }
    update_calls = [c for c in stub_uc.calls if c[0] == "config_update"]
    assert update_calls, "config_update was not called"
    _name, kwargs = update_calls[-1]
    assert kwargs["patch"] == {
        "external_metadata": {
            "enabled": True,
            "default_provider": "javdb",
            "enabled_providers": ["avwiki", "javbus", "fc2", "javdb"],
            "ttl_seconds": 2592000,
            "failure_cooldown_seconds": 300,
            "rate_limit_window_seconds": 60,
            "rate_limit_max_requests": 100,
        }
    }
    forbidden = {"deliver_defaults", "deliver_115", "deliver_cd2", "browser", "deliver"}
    assert forbidden.isdisjoint(kwargs["patch"])


def test_poster_external_meta_refresh_without_provider_uses_context_chain(
    client: TestClient,
    stub_uc: StubUsecase,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Any,
) -> None:
    async def setup_pool():
        pool = await create_sqlite_pool(str(tmp_path / "external-meta-route-fallback.db"))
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
                "title": "SSIS-001 中文字幕",
                "source": "sht",
                "section": "高清中文字幕",
                "status": "undelivered",
                "number": "SSIS-001",
            },
            "meta": {},
            "error": None,
        },
    )
    monkeypatch.setattr(
        crawler_api,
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
    calls: list[str] = []

    async def javbus_fetcher(_number: str, provider: str = "javbus") -> Any:
        calls.append(provider)
        raise RuntimeError("javbus not found")

    async def javdb_fetcher(number: str, provider: str = "javdb") -> Any:
        calls.append(provider)
        return {"number": number, "provider": provider, "title": "javdb fallback title"}

    monkeypatch.setattr(
        crawler_api,
        "_external_meta_fetcher_for",
        lambda provider: {"javbus": javbus_fetcher, "javdb": javdb_fetcher}[provider],
        raising=False,
    )
    try:
        resp = client.post("/admin/crawler/api/posters/123/external-meta/refresh")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["success"] is True
        assert calls == ["javbus", "javdb"]
        assert body["data"]["externalMeta"]["provider"] == "javdb"
        assert body["data"]["externalMeta"]["title"] == "javdb fallback title"
    finally:
        asyncio.run(pool.close())


def test_poster_external_meta_disabled_provider_is_guarded_without_fetch_call(
    client: TestClient,
    stub_uc: StubUsecase,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Any,
) -> None:
    async def setup_pool():
        pool = await create_sqlite_pool(str(tmp_path / "external-meta-disabled-provider.db"))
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
    monkeypatch.setattr(
        crawler_api,
        "build_ui_config",
        lambda: {"external_metadata": {"enabled": True, "default_provider": "javdb", "enabled_providers": ["javdb"]}},
        raising=False,
    )
    calls: list[str] = []

    async def disabled_fetcher(_number: str, provider: str = "javbus") -> Any:
        calls.append(provider)
        raise AssertionError("disabled provider fetcher must not run")

    monkeypatch.setattr(crawler_api, "_external_meta_fetcher_for", lambda _provider: disabled_fetcher, raising=False)
    try:
        resp = client.post("/admin/crawler/api/posters/123/external-meta/refresh?provider=javbus")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["success"] is True
        assert calls == []
        assert body["data"]["externalMeta"]["status"] == "failed"
        assert body["data"]["externalMeta"]["errorMessage"] == "DISABLED_EXTERNAL_META_PROVIDER"
        row = asyncio.run(pool.fetchone_optional("SELECT * FROM crawler.external_metadata_cache WHERE provider=$1 AND number=$2", "javbus", "SSIS-001"))
        assert row is None
    finally:
        asyncio.run(pool.close())


def test_poster_external_meta_refresh_persists_and_returns_sample_video_url_from_provider(
    client: TestClient,
    stub_uc: StubUsecase,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Any,
) -> None:
    async def setup_pool():
        pool = await create_sqlite_pool(str(tmp_path / "external-meta-sample-video.db"))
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
                "title": "SSIS-001 中文字幕",
                "source": "sht",
                "section": "高清中文字幕",
                "status": "undelivered",
                "number": "SSIS-001",
            },
            "meta": {},
            "error": None,
        },
    )
    monkeypatch.setattr(
        crawler_api,
        "build_ui_config",
        lambda: {"external_metadata": {"enabled": True, "default_provider": "javdb", "enabled_providers": ["javbus", "javdb"]}},
        raising=False,
    )

    async def sample_fetcher(number: str, provider: str = "javbus") -> Any:
        return {
            "number": number,
            "provider": provider,
            "title": "javbus sample title",
            "sampleVideoUrl": "https://video.example/sample.mp4",
        }

    monkeypatch.setattr(crawler_api, "_external_meta_fetcher_for", lambda _provider: sample_fetcher, raising=False)
    try:
        resp = client.post("/admin/crawler/api/posters/123/external-meta/refresh")
        assert resp.status_code == 200, resp.text
        external_meta = resp.json()["data"]["externalMeta"]
        assert external_meta["provider"] == "javbus"
        assert external_meta["sampleVideoUrl"] == "https://video.example/sample.mp4"
        row = asyncio.run(
            pool.fetchone_optional(
                "SELECT raw_json FROM crawler.external_metadata_cache WHERE provider=$1 AND number=$2",
                "javbus",
                "SSIS-001",
            )
        )
        raw_json = json.loads(row["raw_json"]) if isinstance(row["raw_json"], str) else row["raw_json"]
        assert raw_json["sample_video_url"] == "https://video.example/sample.mp4"
    finally:
        asyncio.run(pool.close())


def test_external_meta_refresh_default_is_force_true(
    client: TestClient,
    stub_uc: StubUsecase,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Any,
) -> None:
    async def setup_pool():
        pool = await create_sqlite_pool(str(tmp_path / "external-meta-force-default.db"))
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
                "title": "SSIS-001 中文字幕",
                "source": "sht",
                "section": "高清中文字幕",
                "status": "undelivered",
                "number": "SSIS-001",
            },
            "meta": {},
            "error": None,
        },
    )
    seen: dict[str, Any] = {}

    async def fake_refresh_with_fallback(pool_arg: Any, ctx: Any, config: Any, **kwargs: Any) -> dict[str, Any]:
        seen["force"] = kwargs.get("force")
        return {"status": "fresh", "provider": "javdb", "number": ctx.number, "title": "fresh title"}

    monkeypatch.setattr(crawler_api, "refresh_with_fallback", fake_refresh_with_fallback, raising=False)
    try:
        resp = client.post("/admin/crawler/api/posters/123/external-meta/refresh")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["success"] is True
        assert seen["force"] is True
        assert body["data"]["externalMeta"]["status"] == "fresh"
    finally:
        asyncio.run(pool.close())


def test_external_meta_refresh_force_false_for_automatic_detail_open(
    client: TestClient,
    stub_uc: StubUsecase,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Any,
) -> None:
    async def setup_pool():
        pool = await create_sqlite_pool(str(tmp_path / "external-meta-force-false.db"))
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
                "title": "SSIS-001 中文字幕",
                "source": "sht",
                "section": "高清中文字幕",
                "status": "undelivered",
                "number": "SSIS-001",
            },
            "meta": {},
            "error": None,
        },
    )
    seen: dict[str, Any] = {}

    async def fake_refresh_with_fallback(pool_arg: Any, ctx: Any, config: Any, **kwargs: Any) -> dict[str, Any]:
        seen["force"] = kwargs.get("force")
        return {"status": "fresh", "provider": "javdb", "number": ctx.number, "studio": "自动补全片商"}

    monkeypatch.setattr(crawler_api, "refresh_with_fallback", fake_refresh_with_fallback, raising=False)
    try:
        resp = client.post("/admin/crawler/api/posters/123/external-meta/refresh?force=false")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["success"] is True
        assert seen["force"] is False
        assert body["data"]["externalMeta"]["studio"] == "自动补全片商"
    finally:
        asyncio.run(pool.close())
