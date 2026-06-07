from __future__ import annotations

import re
from datetime import datetime
from typing import List, Optional, Tuple

from domain.models import LocalMeta, MediaInfo, NfoMeta, NfoRating, TmdbMeta

from .zh_cn_common import LINE, format_actors, truncate


def _norm_code(s: str) -> str:
    """将番号/片名中的分隔符去掉，便于做前缀去重。"""
    return re.sub(r"[^0-9A-Za-z]", "", (s or "")).upper()


def _strip_leading_code(title: str, code: str) -> str:
    """去掉片名里重复出现的番号前缀。

    兼容多种分隔符（包含全角/Unicode 连字符），并支持重复多次：
    - "ABF-213 ABF-213 ..."
    - "ABF－213  ABF‑213 ..."（全角/不间断连字符等）
    - "[ABF-213] ABF-213 ..."

    目标：最终只保留一次番号（由模板统一在前面输出）。
    """
    t = (title or "").strip()
    c = (code or "").strip()
    if not t or not c:
        return t

    # ABF-213 -> parts=[ABF, 213]
    parts = [p for p in re.split(r"[^0-9A-Za-z]+", c) if p]
    if not parts:
        return t

    # 常见连字符集合：- _ 空格 以及多种 unicode dash
    sep = r"[-_\s\u2010\u2011\u2012\u2013\u2014\u2212\uFE63\uFF0D]*"
    pat_core = sep.join(map(re.escape, parts))

    # 允许括号包裹，允许重复多次
    lead_re = re.compile(
        rf"^\s*(?:[\[\(【]?\s*{pat_core}\s*[\]\)】]?\s*)+",
        re.IGNORECASE,
    )
    return lead_re.sub("", t).strip()


def _choose_primary_rating(ratings: List[NfoRating]) -> Optional[NfoRating]:
    """在多个评分来源中选一个主评分，优先 javdb > dmm > local > critic。"""
    if not ratings:
        return None
    priority = ("javdb", "dmm", "local", "critic")
    for p in priority:
        cand = [r for r in ratings if (r.source or "").lower() == p]
        if cand:
            return cand[0]
    return ratings[0]


def _format_av_rating_lines(nfo: Optional[NfoMeta]) -> Tuple[Optional[str], Optional[str]]:
    """返回 (overall, details)：

    - overall：⭐ 综合：8.6 · JP-18+
    - details：📊 评分：Ⓛ 8.6/10 · Ⓒ 86.0/100 · Ⓙ 4.3/5
    """
    if not nfo or not nfo.ratings:
        return None, None

    ratings = nfo.ratings

    primary = _choose_primary_rating(ratings)
    if not primary:
        return None, None

    # 统一换算成 10 分制
    if primary.max_value and primary.max_value > 0:
        score_10 = primary.value / primary.max_value * 10.0
    else:
        score_10 = primary.value

    mpaa = nfo.mpaa or ""
    if mpaa:
        overall = f"⭐ 综合：{score_10:.1f} · {mpaa}"
    else:
        overall = f"⭐ 综合：{score_10:.1f}"

    # 各来源详细评分
    icon_map = {
        "local": "Ⓛ",  # local
        "critic": "Ⓒ",  # critic
        "javdb": "Ⓙ",  # JavDB
        "dmm": "Ⓓ",  # DMM
    }

    parts: List[str] = []
    for r in ratings:
        src_raw = (r.source or "").lower()
        icon = icon_map.get(src_raw, "📌")

        if r.max_value:
            frag = f"{icon} {r.value:.1f}/{int(r.max_value)}"
        else:
            frag = f"{icon} {r.value:.1f}/10"

        parts.append(frag)

    details = "📊 评分：" + " · ".join(parts) if parts else None
    return overall, details


def _av_display_title(local: LocalMeta, nfo: Optional[NfoMeta]) -> tuple[str, str]:
    code = (nfo.code if nfo and nfo.code else local.code) or ""
    title = (nfo.title if nfo and nfo.title else local.title) or ""
    title_clean = _strip_leading_code(title, code)
    shown = (code + (" " + title_clean if title_clean else "")).strip() if code else title.strip()
    return code, shown


def _append_av_header(lines: List[str], code: str) -> None:
    lines.append(f"🔞 注意车速：番 {code} 已就绪，系好安全带")
    lines.append(LINE)


def _append_av_ratings(lines: List[str], nfo: Optional[NfoMeta]) -> None:
    overall, details = _format_av_rating_lines(nfo)
    if overall:
        lines.append(overall)
    if details:
        lines.append(details)
    if overall or details:
        lines.append("")


def _append_av_actresses(lines: List[str], local: LocalMeta, nfo: Optional[NfoMeta]) -> None:
    actresses = (nfo.actresses if nfo and nfo.actresses else local.actresses) or []
    actor_str = format_actors(actresses, max_count=3)
    if actor_str:
        lines.append(f"👩‍🎤 演员：{actor_str}")


def _append_av_studio(lines: List[str], nfo: Optional[NfoMeta]) -> None:
    studio = getattr(nfo, "studio", None)
    country = getattr(nfo, "country", None)
    if studio and country:
        lines.append(f"🏢 片商：{studio} · {country}")
    elif studio:
        lines.append(f"🏢 片商：{studio}")
    elif country:
        lines.append(f"🏢 片商：{country}")


def _av_premiere(local: LocalMeta, nfo: Optional[NfoMeta]) -> Optional[str]:
    if getattr(nfo, "release_date", None):
        return nfo.release_date.strftime("%Y-%m-%d")  # type: ignore[attr-defined]
    if getattr(local, "premiere_date", None):
        return local.premiere_date.strftime("%Y-%m-%d")
    if local.year:
        return str(local.year)
    return None


def _append_av_dates(lines: List[str], local: LocalMeta, nfo: Optional[NfoMeta]) -> None:
    premiere = _av_premiere(local, nfo)
    if premiere:
        lines.append(f"📅 发行日：{premiere}")

    date_added: Optional[datetime] = getattr(nfo, "date_added", None) or getattr(local, "date_added", None)
    if isinstance(date_added, datetime):
        dt = date_added.astimezone() if date_added.tzinfo is not None else date_added
        lines.append(f"📥 入库时间：{dt.strftime('%Y-%m-%d %H:%M:%S')}")


def _append_av_tags(lines: List[str], local: LocalMeta, nfo: Optional[NfoMeta]) -> None:
    tags = getattr(nfo, "tags", None) or local.tags or local.genres
    if tags:
        lines.append("🏷️ 标签：" + " / ".join(tags))
        lines.append("")


def _append_av_plot(lines: List[str], local: LocalMeta, nfo: Optional[NfoMeta]) -> None:
    plot = (nfo.plot if nfo and nfo.plot else local.overview) or ""
    plot_short = truncate(plot, max_chars=100)
    if plot_short:
        lines.append("📖 简介：")
        lines.append(plot_short)
        lines.append("")


def _append_av_links(lines: List[str], nfo: Optional[NfoMeta]) -> None:
    link_parts: List[str] = []
    website = getattr(nfo, "website", None)
    trailer_url = getattr(nfo, "trailer_url", None)
    if website:
        link_parts.append(f"[详情]({website})")
    if trailer_url:
        link_parts.append(f"[预告片]({trailer_url})")
    if link_parts:
        lines.append("📎 外链：" + " / ".join(link_parts))


def render_av_notification(
    local: LocalMeta,
    tmdb: Optional[TmdbMeta],
    mediainfo: Optional[MediaInfo],
    nfo: Optional[NfoMeta],
) -> str:
    """成人 AV 模板渲染。"""
    code, shown = _av_display_title(local, nfo)
    lines: List[str] = []

    _append_av_header(lines, code)
    lines.append(f"🎬 片名：{shown}")
    lines.append("")
    _append_av_ratings(lines, nfo)
    _append_av_actresses(lines, local, nfo)
    _append_av_studio(lines, nfo)
    _append_av_dates(lines, local, nfo)
    _append_av_tags(lines, local, nfo)
    _append_av_plot(lines, local, nfo)
    _append_av_links(lines, nfo)
    return "\n".join(lines)
