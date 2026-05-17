from __future__ import annotations

import json

from fastapi.testclient import TestClient

from tests.integration.test_admin_crawler_api import StubUsecase, _ok_data
from tests.integration.test_admin_crawler_api import client as client_fixture
from tests.integration.test_admin_crawler_api import stub_uc as stub_uc_fixture

client = client_fixture
stub_uc = stub_uc_fixture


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
    poster = _ok_data(resp.json())[0]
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
    poster = _ok_data(resp.json())[0]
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
        "item_detail",
        {
            "ok": True,
            "data": {
                "id": "1031191",
                "tid": "1031191",
                "title": "",
                "source": "x1080x",
                "section": "中文字幕",
                "detail_url": "",
                "status": "undelivered",
                "created_at": "2026-05-16 12:45:56",
                "raw": {
                    "summary": "列表详情回填摘要。",
                    "article_identity": {"canonical_detail_url": detail_url},
                    "raw": {
                        "fetch_url": archiver_url,
                        "archiver_url": archiver_url,
                        "fetch_meta": {"challenge_title_after": "ABP-123 真实标题"},
                    },
                },
                "preview_urls": [],
                "delivery_tasks": [],
            },
            "meta": {},
            "error": None,
        },
    )

    resp = client.get("/admin/crawler/api/posters")
    assert resp.status_code == 200, resp.text
    poster = _ok_data(resp.json())[0]
    assert poster["title"] == "ABP-123 真实标题"
    assert poster["link"] == detail_url
    assert poster["desc"] == "列表详情回填摘要。"
    assert ("item_detail", {"item_id": "1031191"}) in stub_uc.calls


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
