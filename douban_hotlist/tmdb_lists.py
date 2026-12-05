"""TMDB charts as hotlist sources: items already carry their TMDB identity, so no Douban lookup is needed."""

from __future__ import annotations

import re
from typing import Any

from .models import HotlistItem, HotlistResult

# key -> (TMDB API path, media type, title, public page)
TMDB_LISTS: dict[str, tuple[str, str, str, str]] = {
    "tmdb_movie_popular": ("/movie/popular", "movie", "TMDB 热门电影", "https://www.themoviedb.org/movie"),
    "tmdb_movie_trending_day": ("/trending/movie/day", "movie", "TMDB 今日趋势电影", "https://www.themoviedb.org/"),
    "tmdb_movie_trending_week": ("/trending/movie/week", "movie", "TMDB 本周趋势电影", "https://www.themoviedb.org/"),
    "tmdb_movie_now_playing": ("/movie/now_playing", "movie", "TMDB 正在热映", "https://www.themoviedb.org/movie/now-playing"),
    "tmdb_movie_upcoming": ("/movie/upcoming", "movie", "TMDB 即将上映", "https://www.themoviedb.org/movie/upcoming"),
    "tmdb_movie_top_rated": ("/movie/top_rated", "movie", "TMDB 高分电影", "https://www.themoviedb.org/movie/top-rated"),
    "tmdb_tv_popular": ("/tv/popular", "tv", "TMDB 热门剧集", "https://www.themoviedb.org/tv"),
    "tmdb_tv_trending_day": ("/trending/tv/day", "tv", "TMDB 今日趋势剧集", "https://www.themoviedb.org/"),
    "tmdb_tv_trending_week": ("/trending/tv/week", "tv", "TMDB 本周趋势剧集", "https://www.themoviedb.org/"),
    "tmdb_tv_on_the_air": ("/tv/on_the_air", "tv", "TMDB 正在播出", "https://www.themoviedb.org/tv/on-the-air"),
    "tmdb_tv_airing_today": ("/tv/airing_today", "tv", "TMDB 今日播出", "https://www.themoviedb.org/tv/airing-today"),
    "tmdb_tv_top_rated": ("/tv/top_rated", "tv", "TMDB 高分剧集", "https://www.themoviedb.org/tv/top-rated"),
}
_SUBJECT = re.compile(r"tmdb-(movie|tv)-([1-9][0-9]{0,9})\Z")
_YEAR = re.compile(r"([12][0-9]{3})-")
_POSTER_BASE = "https://image.tmdb.org/t/p/w342"
_PAGE_SIZE = 20


class TmdbListError(RuntimeError):
    """The TMDB chart could not be read; the poll keeps its previous snapshot."""


def is_tmdb_list(list_key: str) -> bool:
    return str(list_key or "").strip() in TMDB_LISTS


def tmdb_subject_id(media_type: str, tmdb_id: int) -> str:
    return f"tmdb-{media_type}-{int(tmdb_id)}"


def parse_tmdb_subject(subject_id: str) -> tuple[str, int] | None:
    match = _SUBJECT.match(str(subject_id or ""))
    return (match.group(1), int(match.group(2))) if match else None


def list_url(list_key: str) -> str:
    return TMDB_LISTS[list_key][3]


def _item(row: Any, media_type: str, rank: int) -> HotlistItem | None:
    if not isinstance(row, dict) or type(row.get("id")) is not int or row["id"] <= 0:
        return None
    title = str(row.get("title") or row.get("name") or row.get("original_title") or row.get("original_name") or "").strip()
    if not title:
        return None
    released = _YEAR.match(str(row.get("release_date") or row.get("first_air_date") or ""))
    rating = row.get("vote_average")
    poster = row.get("poster_path")
    return HotlistItem(
        subject_id=tmdb_subject_id(media_type, row["id"]),
        title=title,
        url=f"https://www.themoviedb.org/{media_type}/{row['id']}",
        rating=float(rating) if isinstance(rating, (int, float)) and rating > 0 else None,
        cover=_POSTER_BASE + poster if isinstance(poster, str) and poster.startswith("/") else None,
        rank=rank,
        year=int(released.group(1)) if released else None,
        media_type=media_type,
    )


async def fetch_tmdb_list(*, list_key: str, count: int = 20, gateway: Any = None) -> HotlistResult:
    path, media_type, title, page = TMDB_LISTS[list_key]
    if gateway is None:
        from ports.app_context import get_ctx_optional

        gateway = getattr(get_ctx_optional(), "tmdb_gateway", None)
    if gateway is None:
        raise TmdbListError("TMDB gateway is unavailable")
    items: list[HotlistItem] = []
    seen: set[str] = set()
    for page_no in range(1, max(1, min(5, (int(count) + _PAGE_SIZE - 1) // _PAGE_SIZE)) + 1):
        payload = await gateway.get_json(path, params={"page": page_no})
        rows = payload.get("results") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            raise TmdbListError("TMDB chart response has no results")
        for row in rows:
            item = _item(row, media_type, len(items) + 1)
            if item is not None and item.subject_id not in seen:
                seen.add(item.subject_id)
                items.append(item)
        if len(rows) < _PAGE_SIZE or len(items) >= count:
            break
    return HotlistResult(list_key=list_key, list_url=page, list_title=title, items=items[: int(count)])


__all__ = ["TMDB_LISTS", "TmdbListError", "fetch_tmdb_list", "is_tmdb_list", "list_url", "parse_tmdb_subject", "tmdb_subject_id"]
