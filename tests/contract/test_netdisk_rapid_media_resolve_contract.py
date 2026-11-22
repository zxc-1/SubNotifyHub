"""POST /api/netdisk-rapid/media/resolve 契约测试。

覆盖：envelope 结构、runtime 未就绪也可用（不依赖 facade）、
key→结果映射、绝对图床 URL 不被脱敏、文本字段仍脱敏、入参校验（空 items / 超 50 条 / 空 name）。
媒体解析编排细节在 tests/unit/test_netdisk_rapid_media_enrichment.py。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

import admin.routes_netdisk_rapid as routes
from admin.routes_base import get_admin_user
from services.netdisk_rapid.media_enrichment import RapidMediaInfo

pytestmark = pytest.mark.contract


def _client(monkeypatch: pytest.MonkeyPatch, infos: dict[str, RapidMediaInfo]) -> TestClient:
    async def _fake_resolve(names, *, poster_cache=None):
        return {name: infos[name] for name in names if name in infos}

    monkeypatch.setattr(routes, "resolve_media_infos", _fake_resolve)

    app = FastAPI()
    app.include_router(routes.router)

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    # 不设 app.state.netdisk_rapid：媒体装饰端点必须在 runtime 未就绪时可用。
    app.state.settings = SimpleNamespace(NETDISK_RAPID_ENABLED=True)
    return TestClient(app)


def _info(matched: bool = True) -> RapidMediaInfo:
    return RapidMediaInfo(
        matched=matched,
        kind="movie" if matched else "file",
        title="沙丘2" if matched else None,
        year=2024 if matched else None,
        rating=8.2 if matched else None,
        poster_url="/poster_cache/p.jpg" if matched else None,
        backdrop_url=None,
    )


def test_resolve_returns_envelope_with_key_mapped_items(monkeypatch: pytest.MonkeyPatch):
    infos = {"Dune.2024.mkv": _info(matched=True), "notes.txt": _info(matched=False)}
    with _client(monkeypatch, infos) as client:
        resp = client.post(
            "/api/netdisk-rapid/media/resolve",
            json={"items": [{"key": "t1", "name": "Dune.2024.mkv"}, {"key": "t2", "name": "notes.txt"}]},
        )

    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert body["error"] is None
    items = body["data"]["items"]
    assert items["t1"]["matched"] is True
    assert items["t1"]["title"] == "沙丘2"
    assert items["t1"]["poster_url"] == "/poster_cache/p.jpg"
    assert items["t2"]["matched"] is False
    assert items["t2"]["kind"] == "file"


def test_resolve_keeps_absolute_tmdb_image_urls(monkeypatch: pytest.MonkeyPatch):
    # poster_cache 未配置或暖缓存失败时，服务层回退原始 TMDB 图床 URL；
    # 这条 URL 不能被通用脱敏改成 [REDACTED_URL]，否则前端拿到的是坏图。
    info = RapidMediaInfo(
        matched=True,
        kind="tv",
        title="三体",
        year=2023,
        rating=7.9,
        poster_url="https://image.tmdb.org/t/p/w500/poster.jpg",
        backdrop_url="https://image.tmdb.org/t/p/w1280/backdrop.jpg",
    )
    with _client(monkeypatch, {"Three.Body.S01E01.mkv": info}) as client:
        resp = client.post("/api/netdisk-rapid/media/resolve", json={"items": [{"key": "t1", "name": "Three.Body.S01E01.mkv"}]})

    assert resp.status_code == 200
    item = resp.json()["data"]["items"]["t1"]
    assert item["poster_url"] == "https://image.tmdb.org/t/p/w500/poster.jpg"
    assert item["backdrop_url"] == "https://image.tmdb.org/t/p/w1280/backdrop.jpg"


def test_resolve_still_redacts_text_fields(monkeypatch: pytest.MonkeyPatch):
    # 只放行图片字段；标题可能来自文件名解析，仍走通用脱敏。
    info = RapidMediaInfo(
        matched=False,
        kind="movie",
        title="分享 https://pan.example.com/s/abc token=secret123",
        year=None,
        rating=None,
        poster_url=None,
        backdrop_url=None,
    )
    with _client(monkeypatch, {"x.mkv": info}) as client:
        resp = client.post("/api/netdisk-rapid/media/resolve", json={"items": [{"key": "t1", "name": "x.mkv"}]})

    assert resp.status_code == 200
    title = resp.json()["data"]["items"]["t1"]["title"]
    assert "secret123" not in title
    assert "pan.example.com" not in title


def test_resolve_rejects_empty_items(monkeypatch: pytest.MonkeyPatch):
    with _client(monkeypatch, {}) as client:
        resp = client.post("/api/netdisk-rapid/media/resolve", json={"items": []})
    assert resp.status_code == 422


def test_resolve_rejects_over_50_items(monkeypatch: pytest.MonkeyPatch):
    payload = {"items": [{"key": f"k{i}", "name": f"m{i}.mkv"} for i in range(51)]}
    with _client(monkeypatch, {}) as client:
        resp = client.post("/api/netdisk-rapid/media/resolve", json=payload)
    assert resp.status_code == 422


def test_resolve_rejects_blank_name(monkeypatch: pytest.MonkeyPatch):
    with _client(monkeypatch, {}) as client:
        resp = client.post("/api/netdisk-rapid/media/resolve", json={"items": [{"key": "t1", "name": "   "}]})
    assert resp.status_code == 422
