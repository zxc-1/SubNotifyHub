"""media_enrichment 单测：文件名 → 媒体信息装饰的降级矩阵。

TMDB 匹配与详情全部 mock（patch 模块内直接引用），只验证本模块的编排：
扩展名短路、命中出图、未命中保留解析标题、异常静默降级、按 basename 缓存与去重。
"""

from __future__ import annotations

import pytest

import services.netdisk_rapid.media_enrichment as me

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _clean_cache():
    me.clear_media_cache()
    yield
    me.clear_media_cache()


class _FakePosterCache:
    def __init__(self, mapping: dict[str, str] | None = None) -> None:
        self.requested: list[str] = []
        self._mapping = mapping or {}

    async def cache_remote_url(self, url: str) -> str | None:
        self.requested.append(url)
        return self._mapping.get(url)


def _guess_result(*, picked: dict | None, title: str = "Dune", year: int | None = 2024, media_type: str = "movie"):
    return {"ok": True, "title": title, "year": year, "media_type": media_type, "candidates": [], "picked": picked}


async def test_non_video_extension_short_circuits(monkeypatch: pytest.MonkeyPatch):
    async def _fail_guess(*args, **kwargs):
        raise AssertionError("非视频扩展名不应触发 TMDB 匹配")

    monkeypatch.setattr(me, "guess_tmdb_from_filename", _fail_guess)

    infos = await me.resolve_media_infos(["/downloads/notes.txt"])

    info = infos["/downloads/notes.txt"]
    assert info.matched is False
    assert info.kind == "file"
    assert info.title is None


@pytest.mark.parametrize("name", ["83 4K.mkv", "84.2160p.mkv"])
async def test_low_information_numeric_name_skips_tmdb(name: str, monkeypatch: pytest.MonkeyPatch):
    calls: list[str] = []

    async def _guess(candidate: str, *, mode: str = "full"):
        calls.append(candidate)
        return _guess_result(picked=None, title="83", year=None)

    monkeypatch.setattr(me, "guess_tmdb_from_filename", _guess)

    info = (await me.resolve_media_infos([name]))[name]

    assert calls == []
    assert info == me._UNMATCHED_FILE


async def test_numeric_name_with_strong_signal_still_uses_tmdb(monkeypatch: pytest.MonkeyPatch):
    calls: list[str] = []

    async def _guess(name: str, *, mode: str = "full"):
        assert mode == "light"
        calls.append(name)
        return _guess_result(picked=None, title=name, year=None)

    monkeypatch.setattr(me, "guess_tmdb_from_filename", _guess)
    names = ["1917.2019.mkv", "3.Body.Problem.S01E01.mkv", "tmdb-872585.mkv"]

    await me.resolve_media_infos(names)

    assert set(calls) == set(names)


async def test_matched_flow_warms_poster_via_cache(monkeypatch: pytest.MonkeyPatch):
    async def _guess(name: str, *, mode: str = "full"):
        assert mode == "light"
        return _guess_result(picked={"tmdb_id": 693134, "title": "沙丘2", "year": 2024, "media_type": "movie", "rating": 8.2})

    async def _detail(tmdb_id: int, *, prefer_media_type: str | None = None, **kwargs):
        assert tmdb_id == 693134
        assert prefer_media_type == "movie"
        return {"poster_path": "/p.jpg", "backdrop_path": "/b.jpg"}

    poster_url = f"{me._TMDB_IMAGE_BASE}/{me._POSTER_SIZE}/p.jpg"
    backdrop_url = f"{me._TMDB_IMAGE_BASE}/{me._BACKDROP_SIZE}/b.jpg"
    cache = _FakePosterCache({poster_url: "/poster_cache/p.jpg", backdrop_url: "/poster_cache/b.jpg"})
    monkeypatch.setattr(me, "guess_tmdb_from_filename", _guess)
    monkeypatch.setattr(me, "fetch_tmdb_detail", _detail)

    infos = await me.resolve_media_infos(["Dune.Part.Two.2024.2160p.mkv"], poster_cache=cache)

    info = infos["Dune.Part.Two.2024.2160p.mkv"]
    assert info.matched is True
    assert info.kind == "movie"
    assert info.title == "沙丘2"
    assert info.year == 2024
    assert info.rating == 8.2
    assert info.poster_url == "/poster_cache/p.jpg"
    assert info.backdrop_url == "/poster_cache/b.jpg"
    assert cache.requested == [poster_url, backdrop_url]


async def test_unmatched_keeps_parsed_title(monkeypatch: pytest.MonkeyPatch):
    async def _guess(name: str, *, mode: str = "full"):
        return _guess_result(picked=None, title="Beef", year=2023, media_type="tv")

    monkeypatch.setattr(me, "guess_tmdb_from_filename", _guess)

    infos = await me.resolve_media_infos(["Beef.S01.1080p.mkv"])

    info = infos["Beef.S01.1080p.mkv"]
    assert info.matched is False
    assert info.kind == "tv"
    assert info.title == "Beef"
    assert info.year == 2023
    assert info.poster_url is None


async def test_guess_failure_degrades_silently(monkeypatch: pytest.MonkeyPatch):
    async def _guess(name: str, *, mode: str = "full"):
        raise RuntimeError("tmdb down")

    monkeypatch.setattr(me, "guess_tmdb_from_filename", _guess)

    infos = await me.resolve_media_infos(["Movie.2024.mkv"])

    info = infos["Movie.2024.mkv"]
    assert info.matched is False
    assert info.kind == "file"


async def test_cache_avoids_repeat_guess(monkeypatch: pytest.MonkeyPatch):
    calls: list[str] = []

    async def _guess(name: str, *, mode: str = "full"):
        calls.append(name)
        return _guess_result(picked=None)

    monkeypatch.setattr(me, "guess_tmdb_from_filename", _guess)

    await me.resolve_media_infos(["Movie.2024.mkv"])
    await me.resolve_media_infos(["Movie.2024.mkv"])

    assert calls == ["Movie.2024.mkv"]


async def test_poster_cache_missing_falls_back_to_tmdb_url(monkeypatch: pytest.MonkeyPatch):
    async def _guess(name: str, *, mode: str = "full"):
        return _guess_result(picked={"tmdb_id": 1, "title": "X", "year": 2020, "media_type": "movie"})

    async def _detail(tmdb_id: int, **kwargs):
        return {"poster_path": "/p.jpg", "backdrop_path": None}

    monkeypatch.setattr(me, "guess_tmdb_from_filename", _guess)
    monkeypatch.setattr(me, "fetch_tmdb_detail", _detail)

    infos = await me.resolve_media_infos(["X.2020.mkv"], poster_cache=None)

    info = infos["X.2020.mkv"]
    assert info.poster_url == f"{me._TMDB_IMAGE_BASE}/{me._POSTER_SIZE}/p.jpg"
    assert info.backdrop_url is None


async def test_duplicate_names_resolve_once_and_map_back(monkeypatch: pytest.MonkeyPatch):
    calls: list[str] = []

    async def _guess(name: str, *, mode: str = "full"):
        calls.append(name)
        return _guess_result(picked=None)

    monkeypatch.setattr(me, "guess_tmdb_from_filename", _guess)

    names = ["/a/Movie.2024.mkv", "/b/Movie.2024.mkv"]
    infos = await me.resolve_media_infos(names)

    assert calls == ["Movie.2024.mkv"]
    assert set(infos.keys()) == set(names)
    assert infos[names[0]] is infos[names[1]]
