"""重复组媒体信息装饰（media_id → TMDB 片名 / 年份 / 评分 / 海报）。

纯展示增强：不写快照表、不参与扫描与清理。GET /groups 不调远端（P95 预算），
前端拿到列表后按页把 media_id 批量丢进来懒加载。命中后海报 / 背景图尽量暖进
poster_cache（本地 /poster_cache/ URL，浏览器不必直连 TMDB 图床），暖图失败回退 TMDB 图床 URL。

media_id 约定（见 services/dedup/services/result_materializer.py）：
- ``tmdb:<id>``：TMDB 的 movie / tv 是两套 id 空间，先按 movie 查，查不到再按 tv 查；
- ``tmdb:<id>|S01E03`` / ``tmdb:<id>|group:<group_id>``：只有剧集才会带 ``|`` 后缀，一律按 tv 查剧本身；
- ``code:<番号>``、空串及其他格式：不查 TMDB，直接未匹配。

TMDB 未配置 API key 时整批未匹配且不进缓存（补配 key 后立即生效）；单个 id 失败只降级该项。
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Iterable
from dataclasses import dataclass

from core.cache import TTLCache
from core.logging import get_biz_logger_adapter
from core.loop_local import loop_local
from domain.models import TmdbMeta
from ports.settings_provider import get_settings

logger = get_biz_logger_adapter(__name__)

# 命中 24h / 未命中 1h：片名和海报基本不变；未命中给短 TTL，TMDB 数据修正或网络恢复后能较快重试。
_HIT_TTL_S = 24 * 3600
_MISS_TTL_S = 3600

# 单进程限流：一批最多 50 个 id，冷启动时不能把 TMDB / 图床打满。
_MAX_CONCURRENCY = 4

_TMDB_ID_RE = re.compile(r"tmdb:(\d+)", re.IGNORECASE)
_TV_SUFFIX_RE = re.compile(r"S\d{1,3}E\d{1,4}|group:.+", re.IGNORECASE)

# 单项反查可预期的失败：TMDB 返回结构异常（ValueError / TypeError / LookupError / AttributeError）、
# 暖图落盘 IO（OSError）、事件循环或运行时状态异常（RuntimeError）。只降级该项并记日志。
_RESOLVE_ERRORS = (ValueError, TypeError, LookupError, AttributeError, OSError, RuntimeError)


@dataclass(frozen=True)
class DedupMediaInfo:
    matched: bool
    kind: str | None  # movie / tv；未匹配为 None
    title: str | None
    year: int | None
    rating: float | None
    poster_url: str | None
    backdrop_url: str | None


UNMATCHED_MEDIA_INFO = DedupMediaInfo(matched=False, kind=None, title=None, year=None, rating=None, poster_url=None, backdrop_url=None)

# 键 = (类型提示, TMDB id)：同一部剧的不同集共用一份结果。
_MEDIA_CACHE: TTLCache[tuple[str, str], DedupMediaInfo] = TTLCache(maxsize=1024, default_ttl=_HIT_TTL_S)


def _lookup_key(media_id: str) -> tuple[str, str] | None:
    """media_id → (类型提示, TMDB id)；类型提示 "tv" 表示只按剧集查，"auto" 表示先 movie 后 tv。"""
    base, sep, suffix = media_id.strip().partition("|")
    match = _TMDB_ID_RE.fullmatch(base.strip())
    if not match:
        return None
    if not sep:
        return "auto", match.group(1)
    if not _TV_SUFFIX_RE.fullmatch(suffix.strip()):
        return None
    return "tv", match.group(1)


def _kinds_to_try(hint: str) -> tuple[str, ...]:
    return ("tv",) if hint == "tv" else ("movie", "tv")


async def _fetch_tmdb_meta(media_type: str, tmdb_id: str) -> TmdbMeta | None:
    from notifier.metadata.tmdb_client import fetch_tmdb_meta_by_id

    return await fetch_tmdb_meta_by_id(media_type, tmdb_id)


async def _warm_image(poster_cache: object, url: str | None) -> str | None:
    """TMDB 图床 URL 尽量换成 poster_cache 本地 URL；poster_cache 缺失或下载失败时回退原 URL。"""
    if not url:
        return None
    cache_remote_url = getattr(poster_cache, "cache_remote_url", None)
    if cache_remote_url is None:
        return url
    cached = await cache_remote_url(url)
    return str(cached) if cached else url


async def _info_from_meta(meta: TmdbMeta, kind: str, *, poster_cache: object) -> DedupMediaInfo:
    score = meta.score
    return DedupMediaInfo(
        matched=True,
        kind=kind,
        title=str(meta.title or "").strip() or None,
        year=meta.year,
        # TMDB 评分从 0.5 起步，vote_average 为 0 只表示还没人评分，不能展示成 0 分。
        rating=float(score) if score else None,
        poster_url=await _warm_image(poster_cache, meta.poster_url),
        backdrop_url=await _warm_image(poster_cache, meta.backdrop_url),
    )


async def _resolve_one(hint: str, tmdb_id: str, *, poster_cache: object) -> DedupMediaInfo:
    for kind in _kinds_to_try(hint):
        meta = await _fetch_tmdb_meta(kind, tmdb_id)
        if meta is not None:
            return await _info_from_meta(meta, kind, poster_cache=poster_cache)
    return UNMATCHED_MEDIA_INFO


async def _resolve_cached(key: tuple[str, str], *, poster_cache: object) -> DedupMediaInfo:
    cached = _MEDIA_CACHE.get(key)
    if cached is not None:
        return cached
    async with loop_local("dedup:group_media_resolve_sem", lambda: asyncio.Semaphore(_MAX_CONCURRENCY)):
        cached = _MEDIA_CACHE.get(key)  # 排队期间可能已被并发请求解析
        if cached is not None:
            return cached
        hint, tmdb_id = key
        try:
            info = await _resolve_one(hint, tmdb_id, poster_cache=poster_cache)
        except _RESOLVE_ERRORS:
            logger.warn(
                f"[重复清理]媒体信息反查失败：tmdb:{tmdb_id}（类型提示 {hint}）取 TMDB 详情或暖海报时出错，该组按未匹配展示，1 小时后自动重试。"
                "可能原因：TMDB 返回数据异常、网络异常、海报缓存目录写入失败。影响：卡片显示类型占位图与文件名标题，不影响扫描和清理。",
                exc_info=True,
            )
            info = UNMATCHED_MEDIA_INFO
        _MEDIA_CACHE.set(key, info, ttl=_HIT_TTL_S if info.matched else _MISS_TTL_S)
        return info


def _tmdb_configured() -> bool:
    return bool(str(getattr(get_settings(), "TMDB_API_KEY", "") or "").strip())


async def resolve_group_media_infos(media_ids: Iterable[str], *, poster_cache: object = None) -> dict[str, DedupMediaInfo]:
    """批量反查：{原始 media_id → DedupMediaInfo}，每个传入的 media_id 都有一项。"""
    keys = {media_id: _lookup_key(media_id) for media_id in map(str, media_ids)}
    unique_keys = list(dict.fromkeys(key for key in keys.values() if key is not None))
    resolved: dict[tuple[str, str], DedupMediaInfo] = {}
    if unique_keys and _tmdb_configured():
        infos = await asyncio.gather(*(_resolve_cached(key, poster_cache=poster_cache) for key in unique_keys))
        resolved = dict(zip(unique_keys, infos, strict=True))
    elif unique_keys:
        logger.detail("ℹ️ [重复清理]未配置 TMDB_API_KEY：媒体信息反查整批按未匹配返回，不访问 TMDB。", 数量=len(unique_keys))
    return {media_id: resolved.get(key, UNMATCHED_MEDIA_INFO) if key is not None else UNMATCHED_MEDIA_INFO for media_id, key in keys.items()}


def clear_media_cache() -> None:
    """测试用：清空进程内媒体信息缓存。"""
    _MEDIA_CACHE.clear()
