"""秒传任务媒体信息装饰（文件名 → TMDB 标题/年份/海报）。

纯展示增强：不参与任务执行流程、不写任务表。前端拉到任务列表后
把文件名批量丢进来，这里复用 tmdb_match 的完整匹配管线
（guess_tmdb_from_filename：外部 ID 快路 → 文件名解析 → 搜索 → 评分 → 自动挑选），
命中后按 (类型, TMDB id) 反查海报和背景图，并尽量把图暖进 poster_cache
（本地 /poster_cache/ URL，浏览器不必直连 TMDB 图床）。

TMDB 未配置 API key 时搜索层直接返回空候选，这里表现为「未匹配但带解析标题」，
前端据此降级为占位卡；一切失败都不向上抛。
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from dataclasses import dataclass

from core.cache import TTLCache
from core.logging import get_biz_logger_adapter
from domain.models import TmdbMeta
from integrations.tmdb_match import (
    guess_tmdb_from_filename,
    has_tv_hints,
    parse_title_year_from_filename,
)

biz = get_biz_logger_adapter(__name__)

# 非视频扩展名不做 TMDB 匹配：秒传任务里也会出现字幕/压缩包等，配影视海报纯属误导。
_VIDEO_EXTS = frozenset({"mkv", "mp4", "avi", "mov", "wmv", "flv", "rmvb", "webm", "ts", "m2ts", "iso", "mpg", "mpeg", "m4v", "strm"})

# 命中 24h / 未命中 1h：词条和海报基本不变；未命中给短 TTL，
# 用户补配 TMDB key 或上游数据修正后能较快重试。
_HIT_TTL_S = 24 * 3600
_MISS_TTL_S = 3600

# 同名文件在列表里反复出现（分页/刷新/批量子任务），按 basename 缓存整份结果。
_MEDIA_CACHE: TTLCache[str, "RapidMediaInfo"] = TTLCache(maxsize=512, default_ttl=_HIT_TTL_S)

# 单进程限流：一页最多 50 个任务，冷启动时不能把 TMDB / 图床打满。
_RESOLVE_SEMAPHORE = asyncio.Semaphore(4)


@dataclass(frozen=True)
class RapidMediaInfo:
    matched: bool
    kind: str  # movie / tv / file
    title: str | None
    year: int | None
    rating: float | None
    poster_url: str | None
    backdrop_url: str | None


_UNMATCHED_FILE = RapidMediaInfo(matched=False, kind="file", title=None, year=None, rating=None, poster_url=None, backdrop_url=None)


def _basename(name: str) -> str:
    return name.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1].strip()


def _extension(basename: str) -> str:
    if "." not in basename:
        return ""
    return basename.rsplit(".", 1)[-1].lower()


def _is_low_information_numeric_name(basename: str) -> bool:
    title, year, season = parse_title_year_from_filename(basename)
    if year is not None or season is not None or has_tv_hints(basename):
        return False
    return bool(title) and title.isdecimal()


def _as_optional_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    return None


def _as_optional_float(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    return None


async def _fetch_tmdb_images(media_type: str, tmdb_id: int) -> TmdbMeta | None:
    # tmdb_match.fetch_tmdb_detail 的返回（及其缓存）只有标题 / 年份 / 评分，没有图片路径；按 id 反查拿海报和背景图。
    from notifier.metadata.tmdb_client import fetch_tmdb_meta_by_id

    return await fetch_tmdb_meta_by_id(media_type, tmdb_id)


async def _warm_image(poster_cache: object, image_url: str | None) -> str | None:
    """TMDB 图床 URL 尽量换成 poster_cache 本地 URL；失败回退原始 URL。"""
    url = str(image_url or "").strip()
    if not url:
        return None
    cache_remote_url = getattr(poster_cache, "cache_remote_url", None)
    if cache_remote_url is None:
        return url
    try:
        cached = await cache_remote_url(url)
    except Exception:
        biz.detail(
            "ℹ️ [秒传媒体信息]海报暖缓存失败：poster_cache.cache_remote_url 抛出异常，回退原始 TMDB 图床 URL。"
            "可能原因：网络不可达、磁盘写入失败。影响：浏览器将直连 TMDB 图床，可能加载较慢或失败。",
            url=url,
            exc_info=True,
        )
        return url
    return str(cached) if cached else url


async def _resolve_one(basename: str, *, poster_cache: object) -> RapidMediaInfo:
    if _extension(basename) not in _VIDEO_EXTS:
        return _UNMATCHED_FILE
    if _is_low_information_numeric_name(basename):
        return _UNMATCHED_FILE

    guess = await guess_tmdb_from_filename(basename, mode="light")
    parsed_title = str(guess.get("title") or "").strip() or None
    parsed_year = _as_optional_int(guess.get("year"))
    guessed_kind = "tv" if str(guess.get("media_type") or "") == "tv" else "movie"

    picked = guess.get("picked")
    if not isinstance(picked, dict) or not picked.get("tmdb_id"):
        return RapidMediaInfo(
            matched=False,
            kind=guessed_kind,
            title=parsed_title,
            year=parsed_year,
            rating=None,
            poster_url=None,
            backdrop_url=None,
        )

    picked_kind = "tv" if str(picked.get("media_type") or guessed_kind) == "tv" else "movie"
    poster_url: str | None = None
    backdrop_url: str | None = None
    meta = await _fetch_tmdb_images(picked_kind, int(picked["tmdb_id"]))
    if meta is not None:
        poster_url = await _warm_image(poster_cache, meta.poster_url)
        backdrop_url = await _warm_image(poster_cache, meta.backdrop_url)

    return RapidMediaInfo(
        matched=True,
        kind=picked_kind,
        title=str(picked.get("title") or parsed_title or basename),
        year=_as_optional_int(picked.get("year")) or parsed_year,
        rating=_as_optional_float(picked.get("rating")),
        poster_url=poster_url,
        backdrop_url=backdrop_url,
    )


async def resolve_media_infos(names: Iterable[str], *, poster_cache: object = None) -> dict[str, RapidMediaInfo]:
    """批量解析：{原始 name → RapidMediaInfo}。同 basename 只解析一次，失败降级为未匹配。"""
    out: dict[str, RapidMediaInfo] = {}
    by_basename: dict[str, list[str]] = {}
    for raw in names:
        name = str(raw or "").strip()
        if not name:
            continue
        base = _basename(name)
        if not base:
            out[name] = _UNMATCHED_FILE
            continue
        by_basename.setdefault(base, []).append(name)

    async def _task(base: str) -> tuple[str, RapidMediaInfo]:
        cached = _MEDIA_CACHE.get(base)
        if cached is not None:
            return base, cached
        async with _RESOLVE_SEMAPHORE:
            cached = _MEDIA_CACHE.get(base)  # 排队期间可能已被并发请求解析
            if cached is not None:
                return base, cached
            try:
                info = await _resolve_one(base, poster_cache=poster_cache)
            except Exception:
                biz.detail(
                    "ℹ️ [秒传媒体信息]媒体匹配失败：guess/detail 流程抛出异常，该文件按未匹配降级展示。"
                    "可能原因：TMDB 网络异常、文件名解析异常。影响：前端显示占位卡，不影响任务本身。",
                    basename=base[:120],
                    exc_info=True,
                )
                info = _UNMATCHED_FILE
            _MEDIA_CACHE.set(base, info, ttl=_HIT_TTL_S if info.matched else _MISS_TTL_S)
            return base, info

    resolved = await asyncio.gather(*(_task(base) for base in by_basename))
    for base, info in resolved:
        for original in by_basename[base]:
            out[original] = info
    return out


def clear_media_cache() -> None:
    """测试用：清空进程内媒体信息缓存。"""
    _MEDIA_CACHE.clear()
