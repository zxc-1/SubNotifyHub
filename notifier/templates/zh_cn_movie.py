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


def render_movie_notification(
    local: LocalMeta,
    tmdb: Optional[TmdbMeta],
    mediainfo: Optional[MediaInfo],
    nfo: Optional[NfoMeta],
) -> str:
    """普通电影模板渲染。"""

    # 通用：规格 / 演员 / 类型 / 简介
    spec = format_specs(mediainfo)

    # 演员：优先 Emby，本地没有就从 TMDB credits 里兜底
    actor_names = list(getattr(local, "actors", []) or [])
    if (not actor_names) and tmdb and tmdb.raw:
        credits = tmdb.raw.get("credits") or {}
        cast = credits.get("cast") or []
        for c in cast:
            name = (c.get("name") or "").strip()
            if name:
                actor_names.append(name)
        # 去重但保留顺序
        seen = set()
        actor_names = [n for n in actor_names if not (n in seen or seen.add(n))]
    actor_str = format_actors(actor_names, max_count=3)

    genres: List[str] = []
    if tmdb and tmdb.genres:
        genres = tmdb.genres
    elif local.genres:
        genres = local.genres

    plot = local.overview or (tmdb.overview if tmdb else None)
    plot_short = truncate(plot, max_chars=100)

    lines: List[str] = []

    # 头部
    lines.append("🛰 Emby · 新资源已抵达 · 正在为您呈现")
    lines.append(LINE)
    lines.append("#电影")
    lines.append("")

    # 标题
    title = local.title or local.original_title or ""
    lines.append(f"🎬 电影：{title}")

    # 上映年份
    year = local.year or (tmdb.year if tmdb and tmdb.year else None)
    if year:
        lines.append(f"📅 上映：{year}")

    # 入库时间（UTC -> 本地时区）
    if isinstance(getattr(local, "date_added", None), datetime):
        dt = local.date_added
        # 如果是带时区的时间，转成本地时区；否则就按原样用
        if dt.tzinfo is not None:
            dt = dt.astimezone()  # 使用容器本地时区，配合 TZ=Asia/Shanghai
        lines.append(f"📥 入库时间：{dt.strftime('%Y-%m-%d %H:%M:%S')}")

    lines.append("")

    # 类别：电影 · 华语/欧美/韩国/日本（如果判断不出就退回国家/库名）
    cat_parts = ["电影"]
    if getattr(local, "region_bucket", None):
        cat_parts.append(local.region_bucket)
    elif getattr(local, "country", None):
        cat_parts.append(local.country)
    elif getattr(local, "library_name", None):
        cat_parts.append(local.library_name)
    lines.append("📂 类别：" + " · ".join(cat_parts))

    # 语言
    if local.language:
        lines.append(f"🌍 语言：{local.language}")

    # 类型
    if genres:
        lines.append("🎭 类型：" + " / ".join(genres))

    # 规格
    if spec:
        lines.append(f"🧾 规格：{spec}")

    # 演员
    if actor_str:
        lines.append(f"👥 演员：{actor_str}")

    # 评分
    if tmdb and tmdb.score:
        lines.append(f"⭐ 评分：{tmdb.score:.1f}")
    elif local.community_rating:
        lines.append(f"⭐ 评分：{local.community_rating:.1f}")

    # 剧情
    if plot_short:
        lines.append("")
        lines.append("📖 剧情：")
        lines.append(plot_short)

    # 外链：TMDB / IMDB / 豆瓣
    link_parts: List[str] = []

    tmdb_url = build_tmdb_url(tmdb, media_type="movie")
    if tmdb_url:
        link_parts.append(f"[TMDB]({tmdb_url})")

    imdb_url = build_imdb_url(local.imdb_id)
    if imdb_url:
        link_parts.append(f"[IMDB]({imdb_url})")

    douban_url = getattr(local, "douban_url", None)
    if douban_url:
        link_parts.append(f"[豆瓣]({douban_url})")

    if link_parts:
        lines.append("")
        lines.append("📎 外链：" + " / ".join(link_parts))

    return "\n".join(lines)
