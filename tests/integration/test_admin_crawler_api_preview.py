from __future__ import annotations

import asyncio
import base64
import json
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from admin import routes_crawler_api as crawler_api
from crawler import forum_image_mirrors, preview_images
from crawler.db.sqlite import create_sqlite_pool, run_ddl
from services.crawler.admin_usecase_factory import build_crawler_admin_usecase
from services.crawler.external_metadata_config import InMemoryExternalMetadataRateLimiter
from tests.integration.admin_crawler_api_fixtures import client as client_fixture
from tests.integration.admin_crawler_api_fixtures import stub_uc as stub_uc_fixture
from tests.integration.test_admin_crawler_api import _ok_data

client = client_fixture
stub_uc = stub_uc_fixture

DDL = Path("crawler/db/ddl_sqlite.sql")
_TINY_PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
DETAIL = "https://sht.example/t/9401"
FORUM_SHOT = "https://tu.ymawv.la/tupian/forum/9401-1.jpg"
HTML_SHOT = "https://imgfor80.me/images/9401-2.jpg"


@pytest.fixture()
def real_pool(client: TestClient, stub_uc: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path):  # noqa: ARG001
    # 走真实 usecase -> query service -> 白名单 -> 抓取，只替换网络层
    monkeypatch.setattr(crawler_api, "_uc", build_crawler_admin_usecase)
    monkeypatch.setattr(forum_image_mirrors, "_preferred_hosts", {})

    async def setup() -> Any:
        pool = await create_sqlite_pool(str(tmp_path / "preview.sqlite3"))
        await run_ddl(pool, DDL)
        await pool.execute(
            """
            INSERT INTO public.article (id, tid, source, title, publish_date, magnet, preview_images, cover_url, detail_url, section, number)
            VALUES (1, 9401, 'sehuatang', 'SSIS-101 预览代理', '2026-04-24', 'magnet:x', $1, '', $2, '亚洲有码', 'SSIS-101')
            """,
            json.dumps(["https://imgfor80.me/images/9401-0.jpg", FORUM_SHOT, HTML_SHOT, "javascript:alert(1)"]),
            DETAIL,
        )
        return pool

    pool = asyncio.run(setup())
    client.app.state.crawler_db_pool = pool
    yield pool
    asyncio.run(pool.close())


@pytest.fixture()
def upstream(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "tu.ymawv.la":
            raise httpx.ConnectError("connection reset", request=request)
        if request.url.path.endswith("-2.jpg"):
            return httpx.Response(200, content=b"<html>login</html>", headers={"content-type": "image/jpeg"})
        return httpx.Response(200, content=_TINY_PNG, headers={"content-type": "image/png"})

    real_client = preview_images._http_client
    monkeypatch.setattr(preview_images, "_http_client", lambda: real_client(transport=httpx.MockTransport(handler)))
    return seen


def _preview_path(url: str, item_id: int = 1) -> str:
    return "/admin/crawler/api/posters/{}/preview?{}".format(item_id, httpx.QueryParams({"u": url}))


def test_preview_proxies_a_whitelisted_image_through_a_mirror(client: TestClient, real_pool: Any, upstream: list[httpx.Request]) -> None:
    resp = client.get(_preview_path(FORUM_SHOT))

    assert resp.status_code == 200, resp.text
    assert resp.content == _TINY_PNG
    assert resp.headers["content-type"] == "image/png"
    assert resp.headers["cache-control"] == "private, max-age=86400"
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert [r.url.host for r in upstream] == ["tu.ymawv.la", "tu.ewrewej.la"]
    assert upstream[-1].headers["referer"] == DETAIL


def test_preview_refuses_urls_outside_the_article_without_fetching(client: TestClient, real_pool: Any, upstream: list[httpx.Request]) -> None:
    resp = client.get(_preview_path("https://evil.example/a.jpg"))

    assert resp.status_code == 404
    # 空 body：是路由自己拒绝的，不是路由没注册时框架给的 404
    assert resp.content == b""
    assert upstream == []


def test_preview_reports_upstream_failure_as_uncached_502(client: TestClient, real_pool: Any, upstream: list[httpx.Request]) -> None:
    resp = client.get(_preview_path(HTML_SHOT))

    assert resp.status_code == 502
    assert resp.headers["cache-control"] == "no-store"
    assert resp.content == b""


def test_poster_detail_preview_urls_point_at_the_proxy_and_load(client: TestClient, real_pool: Any, upstream: list[httpx.Request]) -> None:
    data = _ok_data(client.get("/admin/crawler/api/posters/1").json())

    # 第 0 张作封面不进画廊；javascript: 这类不可抓取的地址直接丢掉
    assert data["previewUrls"] == [_preview_path(FORUM_SHOT), _preview_path(HTML_SHOT)]
    assert [parse_qs(urlsplit(u).query)["u"][0] for u in data["previewUrls"]] == [FORUM_SHOT, HTML_SHOT]
    assert client.get(data["previewUrls"][0]).status_code == 200


def test_external_meta_refresh_returns_proxied_preview_urls_that_load(
    client: TestClient,
    real_pool: Any,
    upstream: list[httpx.Request],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    shot = "https://awsimgsrc.dmm.co.jp/pics_dig/digital/video/ssis00101/ssis00101jp-1.jpg"

    async def fetcher(number: str, provider: str = "javdb") -> dict[str, Any]:
        return {"number": number, "provider": provider, "title": "第三方标题", "previewUrls": [shot], "providerUrl": "https://www.javbus.com/SSIS-101"}

    monkeypatch.setattr(crawler_api, "_external_meta_fetcher_for", lambda _provider: fetcher, raising=False)
    # 限流器是进程级单例（每 provider 5 分钟 10 次），同进程的其它刷新测试会耗掉额度
    monkeypatch.setattr(crawler_api, "_EXTERNAL_METADATA_RATE_LIMITER", InMemoryExternalMetadataRateLimiter())

    body = client.post("/admin/crawler/api/posters/1/external-meta/refresh").json()
    preview_urls = body["data"]["externalMeta"]["previewUrls"]

    assert preview_urls == [_preview_path(shot)]
    resp = client.get(preview_urls[0])
    assert resp.status_code == 200
    assert upstream[-1].headers["referer"] == "https://www.javbus.com/SSIS-101"
