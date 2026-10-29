"""POST /admin/api/dedup/groups/media 与 GET /admin/api/dedup/groups/media/image 接口测试。

覆盖：envelope 与逐 media_id 映射、图片 URL 指向懒加载端点、去重保序、入参校验（类型 / 超 50 个 / 非 JSON object）、
图片端点重定向与 poster_cache 透传、鉴权。反查编排细节在 tests/unit/dedup/test_group_media_enrichment.py。
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

import services.dedup.services.group_media_enrichment as gme
from admin.routes_base import get_admin_user
from core.bootstrap import create_app
from services.dedup.api.base import get_admin_user as get_dedup_admin_user

_URL = "/admin/api/dedup/groups/media"
_IMAGE_URL = "/admin/api/dedup/groups/media/image"
_ITEM_KEYS = {"matched", "kind", "title", "year", "rating", "poster_url", "backdrop_url"}


def _make_client() -> TestClient:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    return TestClient(app, raise_server_exceptions=False)


def _install_resolver(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    calls: list[list[str]] = []

    async def _resolve(media_ids: list[str]) -> dict[str, gme.DedupMediaInfo]:
        calls.append(list(media_ids))
        return {
            media_id: gme.DedupMediaInfo(
                matched=media_id.startswith("tmdb:"),
                kind="tv" if "|" in media_id else ("movie" if media_id.startswith("tmdb:") else None),
                title="片名" if media_id.startswith("tmdb:") else None,
                year=2024 if media_id.startswith("tmdb:") else None,
                rating=7.9 if media_id.startswith("tmdb:") else None,
                poster_url="https://image.tmdb.org/t/p/w500/p.jpg" if media_id.startswith("tmdb:") else None,
                backdrop_url=None,
            )
            for media_id in media_ids
        }

    monkeypatch.setattr(gme, "resolve_group_media_infos", _resolve)
    return calls


def test_group_media_maps_every_requested_id_to_lazy_image_urls(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _install_resolver(monkeypatch)

    with _make_client() as client:
        response = client.post(_URL, json={"media_ids": ["tmdb:693134", "tmdb:208627|S01E03", "code:SSIS-123", "tmdb:693134"]})

    assert response.status_code == 200
    payload = response.json()
    assert payload["success"] is True
    assert payload["error"] is None
    assert calls == [["tmdb:693134", "tmdb:208627|S01E03", "code:SSIS-123"]]
    items = payload["data"]["items"]
    assert set(payload["data"].keys()) == {"items"}
    assert set(items) == {"tmdb:693134", "tmdb:208627|S01E03", "code:SSIS-123"}
    assert all(set(item.keys()) == _ITEM_KEYS for item in items.values())
    # 图片不直接给 TMDB 图床或 /poster_cache/ 文件 URL：走懒加载端点，加载时再暖进本地缓存
    assert items["tmdb:693134"] == {
        "matched": True,
        "kind": "movie",
        "title": "片名",
        "year": 2024,
        "rating": 7.9,
        "poster_url": f"{_IMAGE_URL}?media_id=tmdb%3A693134&variant=poster",
        "backdrop_url": None,
    }
    assert items["tmdb:208627|S01E03"]["kind"] == "tv"
    assert items["tmdb:208627|S01E03"]["poster_url"] == f"{_IMAGE_URL}?media_id=tmdb%3A208627%7Ctv&variant=poster"
    assert items["code:SSIS-123"] == dict.fromkeys(_ITEM_KEYS) | {"matched": False}


def test_group_media_real_resolver_marks_adult_code_unmatched_without_tmdb() -> None:
    with _make_client() as client:
        response = client.post(_URL, json={"media_ids": ["code:SSIS-123", ""]})

    assert response.status_code == 200
    items = response.json()["data"]["items"]
    assert items == {"code:SSIS-123": dict.fromkeys(_ITEM_KEYS) | {"matched": False}, "": dict.fromkeys(_ITEM_KEYS) | {"matched": False}}


def test_group_media_accepts_empty_list(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_resolver(monkeypatch)

    with _make_client() as client:
        response = client.post(_URL, json={"media_ids": []})

    assert response.status_code == 200
    assert response.json()["data"] == {"items": {}}


def test_group_media_allows_fifty_distinct_ids_after_dedup(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _install_resolver(monkeypatch)
    media_ids = [f"tmdb:{index}" for index in range(50)] + ["tmdb:0", "tmdb:1"]

    with _make_client() as client:
        response = client.post(_URL, json={"media_ids": media_ids})

    assert response.status_code == 200
    assert len(calls[0]) == 50
    assert len(response.json()["data"]["items"]) == 50


def test_group_media_rejects_more_than_fifty_distinct_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _install_resolver(monkeypatch)

    with _make_client() as client:
        response = client.post(_URL, json={"media_ids": [f"tmdb:{index}" for index in range(51)]})

    assert response.status_code == 400
    payload = response.json()
    assert payload["success"] is False
    assert payload["error"]["code"] == "dedup.groups.too_many_media_ids"
    assert calls == []


@pytest.mark.parametrize(
    "body",
    [
        {"media_ids": "tmdb:1"},
        {"media_ids": ["tmdb:1", 2]},
        {"media_ids": ["tmdb:1", None]},
        {"media_ids": None},
        {"ids": ["tmdb:1"]},
    ],
)
def test_group_media_rejects_invalid_media_ids(body: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _install_resolver(monkeypatch)

    with _make_client() as client:
        response = client.post(_URL, json=body)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "dedup.groups.invalid_media_ids"
    assert calls == []


@pytest.mark.parametrize("raw_body", [b'["tmdb:1"]', b"not json"])
def test_group_media_rejects_non_object_body(raw_body: bytes, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _install_resolver(monkeypatch)

    with _make_client() as client:
        response = client.post(_URL, content=raw_body, headers={"Content-Type": "application/json"})

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "dedup.groups.invalid_json"
    assert calls == []


def test_group_media_requires_admin_session(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _install_resolver(monkeypatch)

    with TestClient(create_app(), raise_server_exceptions=False) as client:
        response = client.post(_URL, json={"media_ids": ["tmdb:1"]})

    assert response.status_code == 401
    assert calls == []


def _install_image_resolver(monkeypatch: pytest.MonkeyPatch, result: str | None) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    async def _resolve(media_id: str, variant: str, *, poster_cache: Any = None) -> str | None:
        calls.append({"media_id": media_id, "variant": variant, "poster_cache": poster_cache})
        return result

    monkeypatch.setattr(gme, "resolve_media_image", _resolve)
    return calls


def test_group_media_image_redirects_to_freshly_warmed_url_and_passes_poster_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _install_image_resolver(monkeypatch, "/poster_cache/abc.jpg?v=2")
    poster_cache = object()

    with _make_client() as client:
        client.app.state.poster_cache = poster_cache
        response = client.get(_IMAGE_URL, params={"media_id": "tmdb:208627|tv", "variant": "backdrop"}, follow_redirects=False)

    assert response.status_code == 302
    assert response.headers["location"] == "/poster_cache/abc.jpg?v=2"
    assert calls == [{"media_id": "tmdb:208627|tv", "variant": "backdrop", "poster_cache": poster_cache}]


def test_group_media_image_without_image_is_404(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_image_resolver(monkeypatch, None)

    with _make_client() as client:
        response = client.get(_IMAGE_URL, params={"media_id": "tmdb:404", "variant": "poster"}, follow_redirects=False)

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "dedup.groups.media_image_not_found"


def test_group_media_image_rejects_unknown_variant(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _install_image_resolver(monkeypatch, "/poster_cache/abc.jpg")

    with _make_client() as client:
        response = client.get(_IMAGE_URL, params={"media_id": "tmdb:1", "variant": "thumb"}, follow_redirects=False)

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "dedup.groups.invalid_media_image_variant"
    assert calls == []


def test_group_media_image_requires_admin_session(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _install_image_resolver(monkeypatch, "/poster_cache/abc.jpg")

    with TestClient(create_app(), raise_server_exceptions=False) as client:
        response = client.get(_IMAGE_URL, params={"media_id": "tmdb:1", "variant": "poster"}, follow_redirects=False)

    assert response.status_code == 401
    assert calls == []
