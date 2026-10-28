"""POST /admin/api/dedup/groups/media 接口测试。

覆盖：envelope 与逐 media_id 映射、poster_cache 透传、去重保序、入参校验（类型 / 超 50 个 / 非 JSON object）、
鉴权。反查编排细节在 tests/unit/dedup/test_group_media_enrichment.py。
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
_ITEM_KEYS = {"matched", "kind", "title", "year", "rating", "poster_url", "backdrop_url"}


def _make_client() -> TestClient:
    app = create_app()

    def _admin_user(_request: Request) -> str:
        return "admin"

    app.dependency_overrides[get_admin_user] = _admin_user
    app.dependency_overrides[get_dedup_admin_user] = _admin_user
    return TestClient(app, raise_server_exceptions=False)


def _install_resolver(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    async def _resolve(media_ids: list[str], *, poster_cache: Any = None) -> dict[str, gme.DedupMediaInfo]:
        calls.append({"media_ids": list(media_ids), "poster_cache": poster_cache})
        return {
            media_id: gme.DedupMediaInfo(
                matched=media_id.startswith("tmdb:"),
                kind="tv" if "|" in media_id else ("movie" if media_id.startswith("tmdb:") else None),
                title="片名" if media_id.startswith("tmdb:") else None,
                year=2024 if media_id.startswith("tmdb:") else None,
                rating=7.9 if media_id.startswith("tmdb:") else None,
                poster_url="/poster_cache/p.jpg" if media_id.startswith("tmdb:") else None,
                backdrop_url=None,
            )
            for media_id in media_ids
        }

    monkeypatch.setattr(gme, "resolve_group_media_infos", _resolve)
    return calls


def test_group_media_maps_every_requested_id_and_passes_poster_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _install_resolver(monkeypatch)
    poster_cache = object()

    with _make_client() as client:
        client.app.state.poster_cache = poster_cache
        response = client.post(_URL, json={"media_ids": ["tmdb:693134", "tmdb:208627|S01E03", "code:SSIS-123", "tmdb:693134"]})

    assert response.status_code == 200
    payload = response.json()
    assert payload["success"] is True
    assert payload["error"] is None
    assert calls == [{"media_ids": ["tmdb:693134", "tmdb:208627|S01E03", "code:SSIS-123"], "poster_cache": poster_cache}]
    items = payload["data"]["items"]
    assert set(payload["data"].keys()) == {"items"}
    assert set(items) == {"tmdb:693134", "tmdb:208627|S01E03", "code:SSIS-123"}
    assert all(set(item.keys()) == _ITEM_KEYS for item in items.values())
    assert items["tmdb:693134"] == {
        "matched": True,
        "kind": "movie",
        "title": "片名",
        "year": 2024,
        "rating": 7.9,
        "poster_url": "/poster_cache/p.jpg",
        "backdrop_url": None,
    }
    assert items["tmdb:208627|S01E03"]["kind"] == "tv"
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
    assert len(calls[0]["media_ids"]) == 50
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
