"""从 Emby 入库事件里认出"这是哪部片子 / 哪一集"，给入库监控当判重键。

- 电影 / 视频：用 Item.ProviderIds.Tmdb（没有时由入库监控按片名里的番号兜底，见 :func:`media_code`）。
- 剧集：用「剧集 Id + 季号 + 集号（多集文件带结束集号）」。不用单集的 ProviderIds.Tmdb：
  有的刮削器把整部剧的 TMDB ID 写进每一集，拿它当键会把同一季的不同集判成重复。
  拿不到剧集 Id / 季号 / 集号的剧集返回 None，宁可不判，也不从名字里猜番号。
- 剧、季、合集、音乐等不是单个视频文件的条目返回 None。

同时兼容 Emby 原生 webhook（字段在 Item 里）和插件 / 旧版通知的扁平写法（ItemType / ItemPath 等在顶层）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal, Mapping, Optional

# 没有 Type 的 payload 按历史行为当成电影处理。
FILE_ITEM_TYPES = frozenset({"", "movie", "video", "episode"})

# 片名里的番号；FC2-PPV 必须在通用写法之前，否则会被错认成 PPV-xxx。
_CODE_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        r"(FC2-PPV-\d+)",  # FC2-PPV-1234567
        r"(\d{6}[-_]\d{3})",  # 123456-123
        r"([A-Z]{2,6}-?\d{3,5})",  # ABC-123, SSIS123
    )
)
_CODE_PARTS_RE = re.compile(r"[A-Z]+|\d+")


@dataclass(frozen=True)
class EventIdentity:
    kind: Literal["movie", "episode"]
    media_key: Optional[str]
    tmdb_id: Optional[str] = None
    series_id: Optional[str] = None
    season: Optional[int] = None
    episode: Optional[int] = None
    episode_end: Optional[int] = None


def event_identity(event: Mapping[str, Any]) -> Optional[EventIdentity]:
    item_payload = event.get("Item")
    item = item_payload if isinstance(item_payload, dict) else {}
    item_type = str(item.get("Type") or event.get("ItemType") or event.get("Type") or "").strip().lower()
    if item_type not in FILE_ITEM_TYPES:
        return None
    if item_type == "episode":
        return _episode_identity(item if item else event)
    tmdb_id = _movie_tmdb_id(item, event)
    return EventIdentity(kind="movie", media_key=tmdb_id, tmdb_id=tmdb_id)


def _movie_tmdb_id(item: Mapping[str, Any], event: Mapping[str, Any]) -> Optional[str]:
    provider_ids = item.get("ProviderIds") if isinstance(item.get("ProviderIds"), dict) else event.get("ProviderIds")
    provider_ids = provider_ids if isinstance(provider_ids, dict) else {}
    tmdb_id = provider_ids.get("Tmdb")
    return str(tmdb_id) if tmdb_id else None


def _episode_identity(fields: Mapping[str, Any]) -> Optional[EventIdentity]:
    series_id = str(fields.get("SeriesId") or "").strip()
    season = non_negative_int(fields.get("ParentIndexNumber"))
    episode = non_negative_int(fields.get("IndexNumber"))
    if not series_id or season is None or episode is None:
        return None
    episode_end = non_negative_int(fields.get("IndexNumberEnd"))
    if episode_end is not None and episode_end <= episode:
        episode_end = None
    suffix = f"-E{episode_end:02d}" if episode_end is not None else ""
    return EventIdentity(
        kind="episode",
        media_key=f"ep:{series_id}:S{season:02d}E{episode:02d}{suffix}",
        series_id=series_id,
        season=season,
        episode=episode,
        episode_end=episode_end,
    )


def media_code(name: str) -> Optional[str]:
    """片名 / 文件名里的番号（大写，保留原来的分隔符写法）；没有时返回 None。"""
    for pattern in _CODE_PATTERNS:
        match = pattern.search(name or "")
        if match:
            return match.group(1).upper()
    return None


def code_key(code: str) -> str:
    """番号比较键：不分大小写、不管分隔符和数字的前导零（SSIS-0123 / ssis123 / SSIS-123 是同一部）。"""
    return "-".join(part.lstrip("0") or "0" if part.isdigit() else part for part in _CODE_PARTS_RE.findall(code.upper()))


def is_remote_path(path: Any) -> bool:
    """MediaSource 里的远程播放地址（.strm 指向的 URL，Emby 4.9.3 实测），不是媒体库里的文件路径。"""
    return "://" in str(path or "")


def source_path(source: Mapping[str, Any], item: Mapping[str, Any]) -> str:
    """一个版本在媒体库里的文件路径：MediaSource 的 Path 是远程播放地址时用条目自己的 Path（.strm 文件）。"""
    path = str(source.get("Path") or "").strip()
    if not path or is_remote_path(path):
        path = str(item.get("Path") or "").strip()
    return "" if is_remote_path(path) else path


def path_key(path: Optional[str]) -> str:
    """路径比较键：统一分隔符、去掉结尾斜杠、忽略大小写（与 Emby 扫描源的同路径去重口径一致）。"""
    return str(path or "").strip().replace("\\", "/").rstrip("/").lower()


def non_negative_int(value: Any) -> Optional[int]:
    # 特别篇的季号是 0，不能按真假值判断"缺失"。
    if value is None or isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if number >= 0 else None


def media_size(value: Any) -> int:
    """文件字节数；缺失、非数字或负数按 0 处理。"""
    if isinstance(value, bool):
        return 0
    try:
        return max(int(value), 0)
    except (TypeError, ValueError, OverflowError):
        return 0
