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
