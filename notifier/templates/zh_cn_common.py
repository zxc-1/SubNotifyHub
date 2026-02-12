from __future__ import annotations

from typing import List, Optional

from settings.urls import get_tmdb_detail_url, get_tmdb_image_url, get_imdb_url

from ..models import MediaInfo, TmdbMeta
from ..utils import fmt_size

LINE = "-" * 40


def truncate(text: Optional[str], max_chars: int = 200) -> str:
    """截断长文本，超过 max_chars 末尾加省略号。"""
    if not text:
        return ""
    text = text.strip()
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 3].rstrip() + "..."


def format_actors(names: List[str], max_count: int = 3) -> str:
    """把演员/女优列表格式化为 'A / B / C 等' 这种一行字符串。"""
    arr = [n.strip() for n in names if n and n.strip()]
    if not arr:
        return ""
    if len(arr) <= max_count:
        return " / ".join(arr)
    return " / ".join(arr[:max_count]) + " 等"


def format_resolution(mi: Optional[MediaInfo]) -> Optional[str]:
    """从 MediaInfo 里算出分辨率字符串，比如 '4K (3840×2160)'。"""
    if not mi or not mi.video or not mi.video.width or not mi.video.height:
        return None
    h = mi.video.height
    w = mi.video.width
    if h >= 2160:
        level = "4K"
    elif h >= 1080:
        level = "1080P"
    elif h >= 720:
        level = "720P"
    else:
        level = f"{h}P"
    return f"{level} ({w}×{h})"


def format_specs(mi: Optional[MediaInfo]) -> Optional[str]:
    """规格：4K (3840×2160)｜9.88GB｜H264 / AAC 2.0"""
    if not mi:
        return None

    parts: List[str] = []

    # 分辨率
    res = format_resolution(mi)
    if res:
        parts.append(res)

    # 大小
    if mi.size_bytes:
        parts.append(fmt_size(mi.size_bytes))

    # 编解码信息
    vc = mi.video.codec.upper() if mi.video and mi.video.codec else None
    ac = None
    if mi.audios:
        a0 = mi.audios[0]
        if a0.codec:
            if a0.channels:
                ac = f"{a0.codec.upper()} {a0.channels}"
            else:
                ac = a0.codec.upper()

    if vc or ac:
        if vc and ac:
            parts.append(f"{vc} / {ac}")
        elif vc:
            parts.append(vc)
        else:
            parts.append(ac)

    if not parts:
        return None
    return "｜".join(parts)


def build_tmdb_url(tmdb: Optional[TmdbMeta], media_type: str) -> Optional[str]:
    """
    根据 tmdb_id 和媒体类型生成 TMDB 链接：
    - 剧集：tv
    - 电影：movie
    """
    if not tmdb or not tmdb.tmdb_id:
        return None
    return get_tmdb_detail_url(media_type, tmdb.tmdb_id)


def build_imdb_url(imdb_id: Optional[str]) -> Optional[str]:
    """根据 imdb_id 生成 IMDB 链接。"""
    if not imdb_id:
        return None
    return get_imdb_url(imdb_id.strip())