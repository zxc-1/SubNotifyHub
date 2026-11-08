"""重复组媒体信息装饰（media_id → TMDB 片名 / 年份 / 评分 / 海报）。

纯展示增强：不写快照表、不参与扫描与清理。GET /groups 不调远端（P95 预算），
前端拿到列表后按页把反查键（列表项的 ``media_lookup_id``）批量丢进来懒加载。

反查键约定（media_id 见 services/dedup/services/result_materializer.py）：
- ``tmdb:<id>``：TMDB 的 movie / tv 是两套 id 空间，先按 movie 查，查不到再按 tv 查；
- ``tmdb:<id>|S01E03`` / ``tmdb:<id>|group:<group_id>`` / ``tmdb:<id>|tv``：剧集才带 ``|`` 后缀，一律按 tv 查剧本身。
  集号不是 SxxExx（「第01集」、只有季目录）的剧集组，media_id 是裸 ``tmdb:<id>``，由 ``media_lookup_id``
  按扫描类型与路径结构补上 ``|tv``，否则会被同号电影顶掉片名和海报；
- ``code:<番号>``、空串及其他格式：不查 TMDB，直接未匹配。

缓存只存 TMDB 元数据与图床 URL。海报 / 背景图对外给懒加载端点 ``GET /groups/media/image``：
浏览器加载时才暖进 poster_cache 并重定向到本地 URL，每次加载都重新暖（已缓存时只是一次 stat），
缓存文件被淘汰后会重新下载，而不是 404；暖图失败重定向到 TMDB 图床。

TMDB 未配置 API key 时整批未匹配且不进缓存（补配 key 后立即生效）；单个 id 失败只降级该项。
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from typing import Any
from urllib.parse import unquote, urlencode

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
_TV_SUFFIX_RE = re.compile(r"S\d{1,3}E\d{1,4}|group:.+|tv", re.IGNORECASE)

# 剧集结构信号，只收高精度的：文件名里的 SxxExx / 第N集 / EPnn，或整段目录名就是季目录。
# 「Season of the Witch」「Series 7」这类片名不能命中；命中失误的代价是同号电影被剧集顶掉，比漏判更糟。
_EPISODE_MARK_RE = re.compile(
    r"(?<![A-Za-z])S\d{1,3}[\s._-]*E\d{1,4}(?!\d)|第\s*[0-9一二三四五六七八九十百零〇两]+\s*[集话話](?!团)|(?<![A-Za-z])EP\d{1,4}(?!\d)",
    re.IGNORECASE,
)
_SEASON_DIR_RE = re.compile(r"Season[\s._-]*\d{1,3}|S\d{1,3}|第\s*[0-9一二三四五六七八九十百零〇两]+\s*季", re.IGNORECASE)

_IMAGE_VARIANTS = ("poster", "backdrop")

# 路径里的 TMDB 标签：Emby「[tmdbid=1]」、Jellyfin「[tmdbid-1]」、Plex「{tmdb-1}」
_PATH_TMDB_TAG_RE = re.compile(r"[\[{]\s*tmdb(?:id)?\s*[=_-]\s*(\d+)\s*[\]}]", re.IGNORECASE)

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


def _canonical_lookup_id(key: tuple[str, str]) -> str:
    """同一缓存键的规范反查键：同一部剧的各集共用一个，图片 URL 因此只有一个。"""
    hint, tmdb_id = key
    return f"tmdb:{tmdb_id}|tv" if hint == "tv" else f"tmdb:{tmdb_id}"


def _has_tv_structure(paths: Iterable[str]) -> bool:
    for raw in paths:
        # MediaHelp 代理 URL 的真实文件名在 fileName= 里且被百分号编码，解码后再认。
        text = unquote(str(raw or ""))
        if _EPISODE_MARK_RE.search(text):
            return True
        segments = [segment.strip() for segment in re.split(r"[\\/]", text)]
        if any(_SEASON_DIR_RE.fullmatch(segment) for segment in segments[:-1]):
            return True
    return False


def path_media_lookup_id(path: str, *, provider_tmdb_id: str | None) -> str | None:
    """入库监控日志的反查键：优先取路径里的 tmdbid 标签（取离文件最近的一个），剧集补 ``|tv``。

    Emby 给单集的 ProviderIds.Tmdb 是这一集自己的 id，拿去查剧会查不到或查错，所以只有电影才用它兜底；
    路径为空时认不出是不是剧集，也不兜底。
    """
    text = unquote(str(path or ""))
    if not text.strip():
        return None
    is_tv = _has_tv_structure([text])
    tags = _PATH_TMDB_TAG_RE.findall(text)
    if tags:
        tmdb_id = tags[-1]
        return f"tmdb:{tmdb_id}|tv" if is_tv else f"tmdb:{tmdb_id}"
    provider = str(provider_tmdb_id or "").strip()
    if provider.lower().startswith("tmdb:"):
        provider = provider[len("tmdb:") :]
    if is_tv or not provider.isdecimal():
        return None
    return f"tmdb:{provider}"


def media_lookup_id(media_id: str | None, *, media_type: str | None, paths: Sequence[str]) -> str | None:
    """列表项的反查键：通常就是 media_id；裸 ``tmdb:<id>`` 但确认是剧集时补 ``|tv``，无 media_id 时为 None。

    剧集组的 media_id 只有在路径带 SxxExx 时才有集号后缀；「第01集」或只有季目录的剧集是裸 id，
    按「先 movie 后 tv」会命中同号电影。扫描已标成剧集或路径有剧集结构时，提示只按 tv 查。
    """
    normalized = str(media_id or "").strip()
    if not normalized:
        return None
    if not _TMDB_ID_RE.fullmatch(normalized):
        return normalized
    if str(media_type or "").strip().lower() in {"tv", "series"} or _has_tv_structure(paths):
        return f"{normalized}|tv"
    return normalized


async def _fetch_tmdb_meta(media_type: str, tmdb_id: str) -> TmdbMeta | None:
    from notifier.metadata.tmdb_client import fetch_tmdb_meta_by_id

    return await fetch_tmdb_meta_by_id(media_type, tmdb_id)


def _resolve_slot() -> asyncio.Semaphore:
    # TMDB 详情与暖图下载共用一个并发上限：冷启动一页几十张图，不能把 TMDB / 图床打满。
    return loop_local("dedup:group_media_resolve_sem", lambda: asyncio.Semaphore(_MAX_CONCURRENCY))


async def _warm_image(poster_cache: object, url: str) -> str:
    """TMDB 图床 URL 尽量换成 poster_cache 本地 URL；poster_cache 缺失或下载失败时回退原 URL。"""
    cache_remote_url = getattr(poster_cache, "cache_remote_url", None)
    if cache_remote_url is None:
        return url
    cached = await cache_remote_url(url)
    return str(cached) if cached else url


def _info_from_meta(meta: TmdbMeta, kind: str) -> DedupMediaInfo:
    score = meta.score
    return DedupMediaInfo(
        matched=True,
        kind=kind,
        title=str(meta.title or "").strip() or None,
        year=meta.year,
        # TMDB 评分从 0.5 起步，vote_average 为 0 只表示还没人评分，不能展示成 0 分。
        rating=float(score) if score else None,
        poster_url=meta.poster_url or None,
        backdrop_url=meta.backdrop_url or None,
    )


async def _resolve_one(hint: str, tmdb_id: str) -> DedupMediaInfo:
    for kind in _kinds_to_try(hint):
        meta = await _fetch_tmdb_meta(kind, tmdb_id)
        if meta is not None:
            return _info_from_meta(meta, kind)
    return UNMATCHED_MEDIA_INFO


async def _resolve_cached(key: tuple[str, str]) -> DedupMediaInfo:
    cached = _MEDIA_CACHE.get(key)
    if cached is not None:
        return cached
    async with _resolve_slot():
        cached = _MEDIA_CACHE.get(key)  # 排队期间可能已被并发请求解析
        if cached is not None:
            return cached
        hint, tmdb_id = key
        try:
            info = await _resolve_one(hint, tmdb_id)
        except _RESOLVE_ERRORS:
            logger.warn(
                f"[重复清理]媒体信息反查失败：tmdb:{tmdb_id}（类型提示 {hint}）取 TMDB 详情时出错，该组按未匹配展示，1 小时后自动重试。"
                "可能原因：TMDB 返回数据异常、网络异常。影响：卡片显示类型占位图与文件名标题，不影响扫描和清理。",
                exc_info=True,
            )
            info = UNMATCHED_MEDIA_INFO
        _MEDIA_CACHE.set(key, info, ttl=_HIT_TTL_S if info.matched else _MISS_TTL_S)
        return info


def _tmdb_configured() -> bool:
    return bool(str(getattr(get_settings(), "TMDB_API_KEY", "") or "").strip())


async def resolve_group_media_infos(media_ids: Iterable[str]) -> dict[str, DedupMediaInfo]:
    """批量反查：{原始反查键 → DedupMediaInfo}，每个传入的键都有一项；图片字段是 TMDB 图床 URL。"""
    keys = {media_id: _lookup_key(media_id) for media_id in map(str, media_ids)}
    unique_keys = list(dict.fromkeys(key for key in keys.values() if key is not None))
    resolved: dict[tuple[str, str], DedupMediaInfo] = {}
    if unique_keys and _tmdb_configured():
        infos = await asyncio.gather(*(_resolve_cached(key) for key in unique_keys))
        resolved = dict(zip(unique_keys, infos, strict=True))
    elif unique_keys:
        logger.detail("ℹ️ [重复清理]未配置 TMDB_API_KEY：媒体信息反查整批按未匹配返回，不访问 TMDB。", 数量=len(unique_keys))
    return {media_id: resolved.get(key, UNMATCHED_MEDIA_INFO) if key is not None else UNMATCHED_MEDIA_INFO for media_id, key in keys.items()}


def media_info_payload(infos: dict[str, DedupMediaInfo], *, api_prefix: str) -> dict[str, dict[str, Any]]:
    """接口输出：图片字段换成懒加载端点 URL（TMDB 没有该图时为 None）。"""
    image_endpoint = f"{api_prefix}/groups/media/image"
    payload: dict[str, dict[str, Any]] = {}
    for media_id, info in infos.items():
        item = asdict(info)
        key = _lookup_key(media_id)
        for variant in _IMAGE_VARIANTS:
            field = f"{variant}_url"
            if info.matched and key is not None and item[field]:
                item[field] = f"{image_endpoint}?{urlencode({'media_id': _canonical_lookup_id(key), 'variant': variant})}"
            else:
                item[field] = None
        payload[media_id] = item
    return payload


async def resolve_media_image(media_id: str, variant: str, *, poster_cache: object) -> str | None:
    """图片端点：取（缓存的）TMDB 图床 URL 并暖进 poster_cache，返回本地 URL；暖图失败回退图床 URL，无图为 None。"""
    if variant not in _IMAGE_VARIANTS:
        raise ValueError(f"unsupported media image variant: {variant!r}")
    key = _lookup_key(str(media_id))
    if key is None or not _tmdb_configured():
        return None
    info = await _resolve_cached(key)
    remote_url = info.poster_url if variant == "poster" else info.backdrop_url
    if not remote_url:
        return None
    async with _resolve_slot():
        try:
            return await _warm_image(poster_cache, remote_url)
        except _RESOLVE_ERRORS:
            logger.warn(
                f"[重复清理]图片暖缓存失败：{_canonical_lookup_id(key)} 的{'海报' if variant == 'poster' else '背景图'}下载或写入本地缓存时出错，"
                "本次已回退为重定向到 TMDB 图床，浏览器需能直连图床才看得到这张图。"
                "建议：检查海报缓存目录是否可写、磁盘是否已满，以及容器到 TMDB 图床的网络。",
                exc_info=True,
            )
            return remote_url


def clear_media_cache() -> None:
    """测试用：清空进程内媒体信息缓存。"""
    _MEDIA_CACHE.clear()
