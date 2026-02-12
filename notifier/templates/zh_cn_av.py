from __future__ import annotations

from datetime import datetime
from typing import List, Optional, Tuple

from ..models import LocalMeta, MediaInfo, TmdbMeta, NfoMeta, NfoRating
from .zh_cn_common import LINE, truncate, format_actors

import re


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
        "local": "Ⓛ",   # local
        "critic": "Ⓒ",  # critic
        "javdb": "Ⓙ",   # JavDB
        "dmm": "Ⓓ",     # DMM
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


def render_av_notification(
    local: LocalMeta,
    tmdb: Optional[TmdbMeta],
    mediainfo: Optional[MediaInfo],
    nfo: Optional[NfoMeta],
) -> str:
    """成人 AV 模板渲染。"""
    code = (nfo.code if nfo and nfo.code else local.code) or ""
    title = (nfo.title if nfo and nfo.title else local.title) or ""

    lines: List[str] = []

    # 头部
    lines.append(f"🔞 注意车速：番 {code} 已就绪，系好安全带")
    lines.append(LINE)

    # 片名：避免 `番号 + 标题里又带番号` 导致重复
    title_clean = _strip_leading_code(title, code)
    if code:
        shown = (code + (" " + title_clean if title_clean else "")).strip()
    else:
        shown = title.strip()
    lines.append(f"🎬 片名：{shown}")
    lines.append("")

    # 评分（综合 + 明细）
    overall, details = _format_av_rating_lines(nfo)
    if overall:
        lines.append(overall)
    if details:
        lines.append(details)
    if overall or details:
        lines.append("")

    # 演员（女优）
    actresses = (nfo.actresses if nfo and nfo.actresses else local.actresses) or []
    actor_str = format_actors(actresses, max_count=3)
    if actor_str:
        lines.append(f"👩‍🎤 演员：{actor_str}")

    # 片商 / 地区
    studio = getattr(nfo, "studio", None)
    country = getattr(nfo, "country", None)
    if studio or country:
        if studio and country:
            lines.append(f"🏢 片商：{studio} · {country}")
        elif studio:
            lines.append(f"🏢 片商：{studio}")
        else:
            lines.append(f"🏢 片商：{country}")

    # 发行日
    premiere: Optional[str] = None
    if getattr(nfo, "release_date", None):
        premiere = nfo.release_date.strftime("%Y-%m-%d")  # type: ignore[attr-defined]
    elif getattr(local, "premiere_date", None):
        premiere = local.premiere_date.strftime("%Y-%m-%d")
    elif local.year:
        premiere = str(local.year)
    if premiere:
        lines.append(f"📅 发行日：{premiere}")

    # 入库时间：优先 NFO，再用 Emby（并转本地时区）
    date_added: Optional[datetime] = getattr(nfo, "date_added", None) or getattr(
        local, "date_added", None
    )
    if isinstance(date_added, datetime):
        dt = date_added
        if dt.tzinfo is not None:
            dt = dt.astimezone()
        lines.append(f"📥 入库时间：{dt.strftime('%Y-%m-%d %H:%M:%S')}")

    # 标签
    tags = getattr(nfo, "tags", None) or local.tags or local.genres
    if tags:
        lines.append("🏷️ 标签：" + " / ".join(tags))
        lines.append("")

    # 简介
    plot = (nfo.plot if nfo and nfo.plot else local.overview) or ""
    plot_short = truncate(plot, max_chars=100)
    if plot_short:
        lines.append("📖 简介：")
        lines.append(plot_short)
        lines.append("")

    # 外链：详情 / 预告片
    link_parts: List[str] = []
    website = getattr(nfo, "website", None)
    trailer_url = getattr(nfo, "trailer_url", None)
    if website:
        link_parts.append(f"[详情]({website})")
    if trailer_url:
        link_parts.append(f"[预告片]({trailer_url})")
    if link_parts:
        lines.append("📎 外链：" + " / ".join(link_parts))

    return "\n".join(lines)