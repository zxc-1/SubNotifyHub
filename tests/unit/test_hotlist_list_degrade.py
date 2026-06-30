from __future__ import annotations

from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

import douban_hotlist.builtins as hotlist_builtins
import douban_hotlist.store as hotlist_store
from admin.routes_base import get_admin_user
from core.bootstrap import create_app


@pytest.fixture()
def client():
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    with TestClient(app) as c:
        yield c


def _unwrap_data(payload: dict[str, Any]) -> dict[str, Any]:
    if payload.get("success") is True and isinstance(payload.get("data"), dict):
        return payload["data"]
    return payload


def test_hotlist_list_degrades_to_empty_when_db_raises(client: TestClient, monkeypatch):
    def _raise_db(*, chat_id=None):
        raise OSError("Read-only file system: '/data'")

    monkeypatch.setattr(hotlist_store, "list_subscriptions", _raise_db)
    monkeypatch.setattr(hotlist_builtins, "get_builtin_lists", lambda: [])

    resp = client.get("/admin/api/hotlist/list")
    assert resp.status_code == 200

    data = _unwrap_data(resp.json())
    assert data.get("subscriptions") == []
    assert data.get("degraded") is True
    assert "降级" in str(data.get("detail") or "")


def test_hotlist_list_passes_pairs_to_count_ignores_bulk(client: TestClient, monkeypatch):
    calls: dict[str, Any] = {}

    monkeypatch.setattr(
        hotlist_store,
        "list_subscriptions",
        lambda *, chat_id=None: [
            {"chat_id": 1001, "list_key": "movie_top250"},
            {"chat_id": 1002, "list_key": "tv_global_best_weekly"},
        ],
    )
    monkeypatch.setattr(hotlist_store, "get_snapshot", lambda *, list_key: {"list_key": list_key, "items": []})

    def _count_ignores_bulk(*, pairs):
        calls["pairs"] = list(pairs)
        return {f"{cid}::{lk}": idx + 1 for idx, (cid, lk) in enumerate(pairs)}

    monkeypatch.setattr(hotlist_store, "count_ignores_bulk", _count_ignores_bulk)
    monkeypatch.setattr(hotlist_builtins, "get_builtin_lists", lambda: [])

    resp = client.get("/admin/api/hotlist/list")
    assert resp.status_code == 200

    data = _unwrap_data(resp.json())
    assert calls["pairs"] == [(1001, "movie_top250"), (1002, "tv_global_best_weekly")]
    assert data.get("ignores", {}).get("1001::movie_top250") == 1
    assert data.get("ignores", {}).get("1002::tv_global_best_weekly") == 2


def test_hotlist_list_rewrites_snapshot_covers_through_poster_cache(client: TestClient, monkeypatch):
    class PosterCache:
        def __init__(self) -> None:
            self.urls: list[str] = []

        async def cache_remote_url(self, url: str) -> str:
            self.urls.append(url)
            return f"/poster_cache/hotlist-{len(self.urls)}.jpg"

    cache = PosterCache()
    client.app.state.poster_cache = cache

    monkeypatch.setattr(
        hotlist_store,
        "list_subscriptions",
        lambda *, chat_id=None: [{"chat_id": 1001, "list_key": "movie_real_time_hotest"}],
    )
    monkeypatch.setattr(
        hotlist_store,
        "get_snapshot",
        lambda *, list_key: {
            "list_key": list_key,
            "last_items": [
                {
                    "title": "抓特务",
                    "cover": "https://img3.doubanio.com/view/photo/m_ratio_poster/public/p2933198755.jpg",
                    "url": "https://www.douban.com/doubanapp/dispatch/movie/36812879",
                }
            ],
        },
    )
    monkeypatch.setattr(hotlist_store, "count_ignores_bulk", lambda *, pairs: {})
    monkeypatch.setattr(hotlist_builtins, "get_builtin_lists", lambda: [])

    resp = client.get("/admin/api/hotlist/list")
    assert resp.status_code == 200

    data = _unwrap_data(resp.json())
    item = data["snapshots"]["movie_real_time_hotest"]["last_items"][0]
    assert cache.urls == ["https://img3.doubanio.com/view/photo/m_ratio_poster/public/p2933198755.jpg"]
    assert item["cover"] == "/poster_cache/hotlist-1.jpg"


def test_hotlist_list_fetches_builtin_snapshot_on_demand(client: TestClient, monkeypatch):
    """无快照的内置榜单：首屏不阻塞（snapshots 不含该榜单），后台任务抓取并落库。

    落库会触发快照 WebSocket 推送，前端异步补上封面。这里验证后台任务确实抓取+落库，
    且首屏响应不等待抓取结果。"""
    import douban_hotlist.poll_fetch as poll_fetch
    import douban_hotlist.store_snapshot_ops as snapshot_ops
    from douban_hotlist.models import HotlistItem, HotlistResult

    class PosterCache:
        def __init__(self) -> None:
            self.urls: list[str] = []

        async def cache_remote_url(self, url: str) -> str:
            self.urls.append(url)
            return f"/poster_cache/hotlist-{len(self.urls)}.jpg"

    cache = PosterCache()
    client.app.state.poster_cache = cache

    monkeypatch.setattr(hotlist_store, "list_subscriptions", lambda *, chat_id=None: [])
    # 内置榜单无快照（get_snapshot 返回 None）→ 触发按需抓取
    monkeypatch.setattr(hotlist_store, "get_snapshot", lambda *, list_key: None)
    monkeypatch.setattr(hotlist_store, "count_ignores_bulk", lambda *, pairs: {})
    monkeypatch.setattr(
        hotlist_builtins,
        "get_builtin_lists",
        lambda: [
            {
                "key": "movie_top250",
                "title": "豆瓣电影 Top250",
                "url": "https://m.douban.com/subject_collection/movie_top250",
            }
        ],
    )

    fetch_calls: list[str] = []

    async def _fake_fetch(*, list_key: str, list_url: str, count: int = 20) -> HotlistResult:
        fetch_calls.append(list_key)
        return HotlistResult(
            list_key=list_key,
            list_url=list_url,
            list_title="豆瓣电影 Top250",
            items=[
                HotlistItem(
                    subject_id="1292052",
                    title="肖申克的救赎",
                    url="https://movie.douban.com/subject/1292052/",
                    cover="https://img.doubanio.com/p1.jpg",
                    rating=9.7,
                    rank=1,
                )
            ],
        )

    monkeypatch.setattr(poll_fetch, "fetch_and_parse_page", _fake_fetch)

    persisted: dict[str, Any] = {}

    def _fake_persist(*, list_key: str, list_title: str, items, items_hash: str) -> None:
        item_list = list(items)
        persisted["list_key"] = list_key
        persisted["count"] = len(item_list)
        persisted["covers"] = [getattr(it, "cover", None) for it in item_list]

    monkeypatch.setattr(snapshot_ops, "update_snapshot_success", _fake_persist)

    resp = client.get("/admin/api/hotlist/list")
    assert resp.status_code == 200

    # 首屏不阻塞：响应不含按需抓取的榜单快照（封面由后台任务经 WebSocket 异步补上）。
    data = _unwrap_data(resp.json())
    assert "movie_top250" not in data["snapshots"]

    # TestClient 会等待 BackgroundTasks 完成：后台确实抓取并落库。
    assert fetch_calls == ["movie_top250"]
    assert persisted["list_key"] == "movie_top250"
    assert persisted["count"] == 1
    # 落库前封面已暖到 /poster_cache，落库与 WS 推送均携带缓存 URL（而非原始豆瓣 URL）。
    assert cache.urls == ["https://img.doubanio.com/p1.jpg"]
    assert persisted["covers"] == ["/poster_cache/hotlist-1.jpg"]
