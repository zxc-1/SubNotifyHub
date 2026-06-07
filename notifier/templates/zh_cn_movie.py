from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from domain.models import LocalMeta, MediaInfo, NfoMeta, TmdbMeta

from .zh_cn_common import (
    LINE,
    build_imdb_url,
    build_tmdb_url,
    format_actors,
    format_specs,
    truncate,
)


def _movie_actor_names(local: LocalMeta, tmdb: Optional[TmdbMeta]) -> List[str]:
    actor_names = list(getattr(local, "actors", []) or [])
    if actor_names or not (tmdb and tmdb.raw):
        return actor_names
    cast = (tmdb.raw.get("credits") or {}).get("cast") or []
    for cast_member in cast:
        name = (cast_member.get("name") or "").strip()
        if name:
            actor_names.append(name)
    return list(dict.fromkeys(actor_names))


def _movie_genres(local: LocalMeta, tmdb: Optional[TmdbMeta]) -> List[str]:
    if tmdb and tmdb.genres:
        return tmdb.genres
    return local.genres or []


def _append_movie_header(lines: List[str]) -> None:
    lines.append("🛰 Emby · 新资源已抵达 · 正在为您呈现")
    lines.append(LINE)
    lines.append("#电影")
    lines.append("")


def _append_movie_identity(lines: List[str], local: LocalMeta, tmdb: Optional[TmdbMeta]) -> None:
    title = local.title or local.original_title or ""
    lines.append(f"🎬 电影：{title}")
    year = local.year or (tmdb.year if tmdb and tmdb.year else None)
    if year:
        lines.append(f"📅 上映：{year}")


def _append_movie_date_added(lines: List[str], local: LocalMeta) -> None:
    if not isinstance(getattr(local, "date_added", None), datetime):
        return
    dt = local.date_added
    if dt.tzinfo is not None:
        dt = dt.astimezone()
    lines.append(f"📥 入库时间：{dt.strftime('%Y-%m-%d %H:%M:%S')}")


def _movie_category_parts(local: LocalMeta) -> List[str]:
    parts = ["电影"]
    if getattr(local, "region_bucket", None):
        parts.append(local.region_bucket)
    elif getattr(local, "country", None):
        parts.append(local.country)
    elif getattr(local, "library_name", None):
        parts.append(local.library_name)
    return parts


def _append_movie_details(lines: List[str], local: LocalMeta, *, genres: List[str], spec: str, actor_str: str) -> None:
    lines.append("📂 类别：" + " · ".join(_movie_category_parts(local)))
    if local.language:
        lines.append(f"🌍 语言：{local.language}")
    if genres:
        lines.append("🎭 类型：" + " / ".join(genres))
    if spec:
        lines.append(f"🧾 规格：{spec}")
    if actor_str:
        lines.append(f"👥 演员：{actor_str}")


def _append_movie_rating(lines: List[str], local: LocalMeta, tmdb: Optional[TmdbMeta]) -> None:
    if tmdb and tmdb.score:
        lines.append(f"⭐ 评分：{tmdb.score:.1f}")
    elif local.community_rating:
        lines.append(f"⭐ 评分：{local.community_rating:.1f}")


def _append_movie_plot(lines: List[str], plot_short: str) -> None:
    if plot_short:
        lines.append("")
        lines.append("📖 剧情：")
        lines.append(plot_short)


def _movie_link_parts(local: LocalMeta, tmdb: Optional[TmdbMeta]) -> List[str]:
    parts: List[str] = []
    tmdb_url = build_tmdb_url(tmdb, media_type="movie")
    imdb_url = build_imdb_url(local.imdb_id)
    douban_url = getattr(local, "douban_url", None)
    if tmdb_url:
        parts.append(f"[TMDB]({tmdb_url})")
    if imdb_url:
        parts.append(f"[IMDB]({imdb_url})")
    if douban_url:
        parts.append(f"[豆瓣]({douban_url})")
    return parts


def _append_movie_links(lines: List[str], local: LocalMeta, tmdb: Optional[TmdbMeta]) -> None:
    link_parts = _movie_link_parts(local, tmdb)
    if link_parts:
        lines.append("")
        lines.append("📎 外链：" + " / ".join(link_parts))


def render_movie_notification(
    local: LocalMeta,
    tmdb: Optional[TmdbMeta],
    mediainfo: Optional[MediaInfo],
    nfo: Optional[NfoMeta],
) -> str:
    """普通电影模板渲染。"""
    spec = format_specs(mediainfo)
    actor_str = format_actors(_movie_actor_names(local, tmdb), max_count=3)
    genres = _movie_genres(local, tmdb)
    plot = local.overview or (tmdb.overview if tmdb else None)
    lines: List[str] = []

    _append_movie_header(lines)
    _append_movie_identity(lines, local, tmdb)
    _append_movie_date_added(lines, local)
    lines.append("")
    _append_movie_details(lines, local, genres=genres, spec=spec, actor_str=actor_str)
    _append_movie_rating(lines, local, tmdb)
    _append_movie_plot(lines, truncate(plot, max_chars=100))
    _append_movie_links(lines, local, tmdb)
    return "\n".join(lines)
