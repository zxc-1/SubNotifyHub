from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from core.logging import get_biz_logger
from domain.models import LocalMeta, MediaInfo, NfoMeta, TmdbMeta

from .zh_cn_common import (
    LINE,
    build_imdb_url,
    build_tmdb_url,
    format_actors,
    format_specs,
    truncate,
)

biz = get_biz_logger(__name__)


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


def _series_actor_names(local: LocalMeta, tmdb: Optional[TmdbMeta]) -> List[str]:
    actor_names = list(getattr(local, "actors", []) or [])
    if actor_names or not (tmdb and tmdb.raw):
        return actor_names
    cast = (tmdb.raw.get("credits") or {}).get("cast") or []
    for cast_member in cast:
        name = (cast_member.get("name") or "").strip()
        if name:
            actor_names.append(name)
    return list(dict.fromkeys(actor_names))


def _series_genres(local: LocalMeta, tmdb: Optional[TmdbMeta]) -> List[str]:
    if tmdb and tmdb.genres:
        return tmdb.genres
    return local.genres or []


def _append_series_header(lines: List[str]) -> None:
    lines.append("🛰 Emby · 新资源已抵达 · 正在为您呈现")
    lines.append(LINE)
    lines.append("#剧集")
    lines.append("")


def _format_series_episode_code(local: LocalMeta) -> str:
    season = getattr(local, "season_number", None)
    episode = getattr(local, "episode_number", None)
    if season is not None and episode is not None:
        try:
            return f"S{int(season):02d}E{int(episode):02d}"
        except Exception as e:
            biz.warn_once("⚠️ 格式化季集号失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
            return f"S{season}E{episode}"
    if episode is not None:
        try:
            return f"E{int(episode):02d}"
        except Exception as e:
            biz.warn_once("⚠️ 格式化集号失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
            return f"E{episode}"
    return ""


def _append_series_identity(lines: List[str], local: LocalMeta, tmdb: Optional[TmdbMeta]) -> None:
    series_name = getattr(local, "series_name", None) or local.title or ""
    episode_name = _clean_episode_title(getattr(local, "episode_name", None) or "", series_name)
    episode_code = _format_series_episode_code(local)
    lines.append(f"📺 剧集：{series_name}")
    if episode_code and episode_name:
        lines.append(f"📼 集数：{episode_code}·{episode_name}")
    elif episode_code:
        lines.append(f"📼 集数：{episode_code}")

    year = local.year or (tmdb.year if tmdb and tmdb.year else None)
    if year:
        lines.append(f"📅 播出：{year}")


def _append_series_date_added(lines: List[str], local: LocalMeta) -> None:
    if not isinstance(getattr(local, "date_added", None), datetime):
        return
    dt = local.date_added
    if dt.tzinfo is not None:
        dt = dt.astimezone()
    lines.append(f"📥 入库时间：{dt.strftime('%Y-%m-%d %H:%M:%S')}")


def _series_category_parts(local: LocalMeta) -> List[str]:
    parts = ["电视剧"]
    if getattr(local, "region_bucket", None):
        parts.append(local.region_bucket)
    elif local.library_name:
        parts.append(local.library_name)
    elif getattr(local, "country", None):
        parts.append(local.country)
    return parts


def _append_series_details(lines: List[str], local: LocalMeta, *, genres: List[str], spec: str, actor_str: str) -> None:
    lines.append("📂 类别：" + " · ".join(_series_category_parts(local)))
    if local.language:
        lines.append(f"🌍 语言：{local.language}")
    if genres:
        lines.append("🎭 类型：" + " / ".join(genres))
    if spec:
        lines.append(f"🧾 规格：{spec}")
    if actor_str:
        lines.append(f"👥 演员：{actor_str}")


def _append_series_rating(lines: List[str], local: LocalMeta, tmdb: Optional[TmdbMeta]) -> None:
    if tmdb and tmdb.score:
        lines.append(f"⭐ 评分：{tmdb.score:.1f}")
    elif local.community_rating:
        lines.append(f"⭐ 评分：{local.community_rating:.1f}")


def _append_series_plot(lines: List[str], plot_short: str) -> None:
    if plot_short:
        lines.append("")
        lines.append("📖 剧情：")
        lines.append(plot_short)


def _series_link_parts(local: LocalMeta, tmdb: Optional[TmdbMeta]) -> List[str]:
    parts: List[str] = []
    tmdb_url = build_tmdb_url(tmdb, media_type="series")
    imdb_url = build_imdb_url(local.imdb_id)
    douban_url = getattr(local, "douban_url", None)
    if tmdb_url:
        parts.append(f"[TMDB]({tmdb_url})")
    if imdb_url:
        parts.append(f"[IMDB]({imdb_url})")
    if douban_url:
        parts.append(f"[豆瓣]({douban_url})")
    return parts


def _append_series_links(lines: List[str], local: LocalMeta, tmdb: Optional[TmdbMeta]) -> None:
    link_parts = _series_link_parts(local, tmdb)
    if link_parts:
        lines.append("")
        lines.append("📎 外链：" + " / ".join(link_parts))


def render_series_notification(
    local: LocalMeta,
    tmdb: Optional[TmdbMeta],
    mediainfo: Optional[MediaInfo],
    nfo: Optional[NfoMeta],
) -> str:
    """普通剧集模板渲染。"""
    spec = format_specs(mediainfo)
    actor_str = format_actors(_series_actor_names(local, tmdb), max_count=3)
    genres = _series_genres(local, tmdb)
    plot = local.overview or (tmdb.overview if tmdb else None)
    lines: List[str] = []

    _append_series_header(lines)
    _append_series_identity(lines, local, tmdb)
    _append_series_date_added(lines, local)
    lines.append("")
    _append_series_details(lines, local, genres=genres, spec=spec, actor_str=actor_str)
    _append_series_rating(lines, local, tmdb)
    _append_series_plot(lines, truncate(plot, max_chars=100))
    _append_series_links(lines, local, tmdb)
    return "\n".join(lines)
