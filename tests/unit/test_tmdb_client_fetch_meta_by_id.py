"""notifier.metadata.tmdb_client.fetch_tmdb_meta_by_id 单测。

按 (类型, TMDB id) 取一条精简元数据：只按调用方给定的类型查一次，不跨类型兜底；
不写共享 TMDB 元数据缓存（那份缓存由通知链路写入完整详情，精简结果不能覆盖它）。
TMDB 网关调用全部 mock。
"""

from __future__ import annotations

from typing import Any

import pytest

import notifier.metadata.tmdb_client as tmdb_client

pytestmark = pytest.mark.asyncio


def _forbid_shared_cache() -> Any:
    raise AssertionError("fetch_tmdb_meta_by_id 不应读写共享 TMDB 元数据缓存")


async def test_fetch_meta_by_id_maps_detail_with_single_typed_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str, Any]] = []

    async def _detail(media_type: str, tmdb_id: Any, *, append_to_response: str | None = None) -> dict[str, Any]:
        calls.append((media_type, str(tmdb_id), append_to_response))
        return {
            "id": 208627,
            "name": "怪奇物语",
            "first_air_date": "2016-07-15",
            "vote_average": 8.6,
            "vote_count": 19000,
            "poster_path": "/p.jpg",
            "backdrop_path": "/b.jpg",
        }

    monkeypatch.setattr(tmdb_client, "_tmdb_fetch_detail", _detail)
    monkeypatch.setattr(tmdb_client, "_get_tmdb_cache", _forbid_shared_cache)

    meta = await tmdb_client.fetch_tmdb_meta_by_id("tv", "208627")

    assert calls == [("tv", "208627", None)]
    assert meta is not None
    assert meta.title == "怪奇物语"
    assert meta.year == 2016
    assert meta.score == 8.6
    assert meta.poster_url is not None and meta.poster_url.endswith("/p.jpg")
    assert meta.backdrop_url is not None and meta.backdrop_url.endswith("/b.jpg")


async def test_fetch_meta_by_id_returns_none_without_cross_type_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    async def _detail(media_type: str, tmdb_id: Any, *, append_to_response: str | None = None) -> None:
        calls.append(media_type)
        return None

    monkeypatch.setattr(tmdb_client, "_tmdb_fetch_detail", _detail)
    monkeypatch.setattr(tmdb_client, "_get_tmdb_cache", _forbid_shared_cache)

    assert await tmdb_client.fetch_tmdb_meta_by_id("movie", 42) is None
    assert calls == ["movie"]


async def test_fetch_meta_by_id_treats_titleless_detail_as_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _detail(media_type: str, tmdb_id: Any, *, append_to_response: str | None = None) -> dict[str, Any]:
        return {"id": 42, "title": "   ", "poster_path": "/p.jpg"}

    monkeypatch.setattr(tmdb_client, "_tmdb_fetch_detail", _detail)

    assert await tmdb_client.fetch_tmdb_meta_by_id("movie", 42) is None


@pytest.mark.parametrize("tmdb_id", ["", "  ", "abc", "-3", "0"])
async def test_fetch_meta_by_id_skips_request_for_invalid_id(tmdb_id: str, monkeypatch: pytest.MonkeyPatch) -> None:
    async def _detail(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("无效 TMDB id 不应发请求")

    monkeypatch.setattr(tmdb_client, "_tmdb_fetch_detail", _detail)

    assert await tmdb_client.fetch_tmdb_meta_by_id("movie", tmdb_id) is None


async def test_fetch_meta_by_id_rejects_unknown_media_type() -> None:
    with pytest.raises(ValueError):
        await tmdb_client.fetch_tmdb_meta_by_id("adult", 42)
