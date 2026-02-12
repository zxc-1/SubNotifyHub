from __future__ import annotations

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)

from datetime import datetime
from typing import List, Optional

from ..models import LocalMeta, MediaInfo, TmdbMeta, NfoMeta
from .zh_cn_common import (
    LINE,
    truncate,
    format_actors,
    format_specs,
    build_tmdb_url,
    build_imdb_url,
)


def _clean_episode_title(raw: str, series_name: str) -> str:
    """Make episode title display-friendly.

    When Emby fails to parse episode name, it may expose a file-name-like string
    (e.g. containing resolution/codec tags or file extensions). In those cases
    we should NOT show it as an episode title.
    """

    title = (raw or "").strip()
    if not title:
        return ""

    series_name = (series_name or "").strip()
    if series_name and title == series_name:
        return ""

    # Quick reject: file extension or path-ish
    lower = title.lower()
    if any(ext in lower for ext in (".mkv", ".mp4", ".avi", ".ts", ".m2ts", ".mov", ".wmv", ".flv")):
        return ""
    if "/" in title or "\\" in title:
        return ""

    # Reject common release tags / technical tokens.
    # (Heuristic; keep conservative to avoid leaking filename fragments.)
    bad_tokens = (
        "2160p",
        "1080p",
        "720p",
        "webrip",
        "web-dl",
        "webdl",
        "bluray",
        "bdrip",
        "hdr",
        "dv",
        "hevc",
        "h265",
        "h.265",
        "x265",
        "x264",
        "aac",
        "ddp",
        "atmos",
        "dts",
        "remux",
        "proper",
        "repack",
    )
    if any(tok in lower for tok in bad_tokens):
        return ""

    # If it looks like a dotted filename, drop.
    if title.count(".") >= 3 or title.count("_") >= 3:
        return ""

    # If it repeats SxxEyy pattern, it's likely part of filename.
    import re

    if re.search(r"\bS\d{1,2}E\d{1,3}\b", title, re.IGNORECASE):
        # Keep if it's *only* the pattern, else drop.
        if re.fullmatch(r"S\d{1,2}E\d{1,3}", title.strip(), re.IGNORECASE):
            return ""
        return ""

    return title


def render_series_notification(
    local: LocalMeta,
    tmdb: Optional[TmdbMeta],
    mediainfo: Optional[MediaInfo],
    nfo: Optional[NfoMeta],
) -> str:
    """普通剧集模板渲染。"""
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
    lines.append("#剧集")
    lines.append("")

    # 标题 & 集数
    series_name = getattr(local, "series_name", None) or local.title or ""
    # Episode title should come from Emby episode name (item.Name) when available.
    # Do NOT fall back to local.title here because it is often a filename-like string.
    episode_name_raw = getattr(local, "episode_name", None) or ""
    season = getattr(local, "season_number", None)
    ep = getattr(local, "episode_number", None)

    lines.append(f"📺 剧集：{series_name}")

    se = ""
    if season is not None and ep is not None:
        try:
            se = f"S{int(season):02d}E{int(ep):02d}"
        except Exception:
            biz.detail("⚠️ 格式化季集号失败", exc_info=True)
            se = f"S{season}E{ep}"
    elif ep is not None:
        try:
            se = f"E{int(ep):02d}"
        except Exception:
            biz.detail("⚠️ 格式化集号失败", exc_info=True)
            se = f"E{ep}"

    ep_title = _clean_episode_title(episode_name_raw, series_name)
    if se:
        if ep_title:
            # Requirement: "📼 集数：S01E16·集标题" (no spaces around '·')
            lines.append(f"📼 集数：{se}·{ep_title}")
        else:
            lines.append(f"📼 集数：{se}")

    # 播出年
    year = local.year or (tmdb.year if tmdb and tmdb.year else None)
    if year:
        lines.append(f"📅 播出：{year}")

    # 入库时间（UTC -> 本地时区）
    if isinstance(getattr(local, "date_added", None), datetime):
        dt = local.date_added
        if dt.tzinfo is not None:
            dt = dt.astimezone()
        lines.append(f"📥 入库时间：{dt.strftime('%Y-%m-%d %H:%M:%S')}")

    lines.append("")

    # 类别：电视剧 · 华语/欧美/韩国/日本（如果判断不出就退回库名/国家）
    cat_parts = ["电视剧"]
    if getattr(local, "region_bucket", None):
        cat_parts.append(local.region_bucket)
    elif local.library_name:
        cat_parts.append(local.library_name)
    elif getattr(local, "country", None):
        cat_parts.append(local.country)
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

    tmdb_url = build_tmdb_url(tmdb, media_type="series")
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