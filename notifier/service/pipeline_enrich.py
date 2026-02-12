from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Optional

from core.logging import get_biz_logger
from core.metrics import metrics
from domain.events import EnrichedContext, MetaContext

from notifier.errors import categorize_exc
from notifier.metadata.mediainfo import load_mediainfo_with_wait
from notifier.metadata.tmdb_client import fetch_tmdb_for
from notifier.service.enrich import (
    _fill_actors_from_tmdb,
    _guess_language,
    _guess_region_bucket,
)
from notifier.service.process_utils import _guess_resolution_from_item_raw, _guess_resolution_from_path
from notifier.utils import build_douban_link, is_adult_content

biz = get_biz_logger(__name__)

async def enrich(ctx: MetaContext) -> EnrichedContext:
    """enrich: adult detect + mediainfo + tmdb + language/region + derived fields."""
    with biz.entry(domain="Pipeline", action="enrich", group_title="丰富元数据"):
        local_meta = ctx.local_meta
        path = ctx.path
        item = ctx.item
        item_raw = ctx.item_raw
        library_name = ctx.library_name
        nfo_meta = ctx.nfo_meta

        # 4) 成人识别
        biz.step("成人内容识别", i=1, total=6)
        is_adult = False
        try:
            is_adult = is_adult_content(local_meta, path=path, library_name=library_name, extra_nfo=nfo_meta)
        except Exception as exc:
            biz.warning("成人识别异常，默认按非成人处理", exc=exc)
            is_adult = False
        local_meta.is_adult = is_adult

        biz.detail("成人识别结果", is_adult=bool(is_adult))
        metrics.inc("content_adult" if is_adult else "content_non_adult")

        # 5) mediainfo（放到线程池里执行，避免阻塞事件循环）
        biz.step("加载 MediaInfo", i=2, total=6)
        mediainfo = None
        if path:
            try:
                biz.detail(
                    "ℹ️ [MediaInfo 加载]开始：准备从媒体文件中提取技术信息。"
                    "MediaInfo 包含视频编码、音频轨道、字幕、分辨率等详细技术参数",
                    path=path
                )
                mediainfo = await asyncio.to_thread(load_mediainfo_with_wait, Path(path))
                biz.detail(
                    "ℹ️ [MediaInfo 加载]完成：媒体文件技术信息提取完成。"
                    "已获取视频编码、音频轨道、字幕等技术参数，用于通知消息展示",
                    found=bool(mediainfo)
                )
            except Exception as exc:
                biz.detail("加载 MediaInfo 失败", category=categorize_exc(exc))
                mediainfo = None

        # 6) TMDB（AV 不需要 TMDB）
        biz.step("获取 TMDB 信息", i=3, total=6)
        tmdb_meta: Optional[TmdbMeta] = None
        if not is_adult:
            try:
                biz.detail("开始获取 TMDB")
                tmdb_meta = await fetch_tmdb_for(item, local_meta)
                biz.detail(
                    "TMDB 获取完成",
                    found=bool(tmdb_meta),
                    tmdb_id=getattr(tmdb_meta, "tmdb_id", None) if tmdb_meta else None,
                )
            except Exception as exc:
                biz.detail("拉取 TMDB 失败", category=categorize_exc(exc))
                tmdb_meta = None

            # 如果 TMDB 有演员列表，可以补到 local_meta（用于模板）
            try:
                if tmdb_meta:
                    _fill_actors_from_tmdb(local_meta, tmdb_meta)
            except (AttributeError, TypeError, ValueError):
                pass

        # 7) 语言 + 地区桶（用于模板）
        biz.step("推断语言和地区", i=4, total=6)
        try:
            lang = _guess_language(local_meta, tmdb_meta, mediainfo, item_raw)
            if lang:
                local_meta.language = lang
        except (ValueError, TypeError, AttributeError):
            pass
        try:
            region_bucket = _guess_region_bucket(local_meta, tmdb_meta, nfo_meta, item_raw)
            if region_bucket:
                local_meta.region_bucket = region_bucket
        except (ValueError, TypeError, AttributeError):
            pass

        # 8) 分辨率
        biz.step("推断分辨率", i=5, total=6)
        try:
            h = None
            if mediainfo is not None and getattr(mediainfo, "video", None) is not None:
                try:
                    h = mediainfo.video.height
                except (AttributeError, TypeError):
                    h = None
            if h is None:
                h = _guess_resolution_from_item_raw(item_raw)
            if h is None and path:
                h = _guess_resolution_from_path(path)
            if h is not None:
                if h >= 2000:
                    local_meta.resolution = "4K"
                elif h >= 1000:
                    local_meta.resolution = "1080p"
                else:
                    local_meta.resolution = f"{h}p"
        except (ValueError, TypeError, AttributeError):
            pass

        # 9) 豆瓣链接
        biz.step("生成豆瓣链接", i=6, total=6)
        try:
            if not local_meta.douban_url:
                douban_title = None
                if local_meta.media_type in ("Episode", "Season", "Series") and local_meta.series_name:
                    douban_title = local_meta.series_name
                else:
                    douban_title = getattr(local_meta, "title", None) or (tmdb_meta.title if tmdb_meta else None)
                douban_year = getattr(local_meta, "year", None) or (tmdb_meta.year if tmdb_meta else None)
                local_meta.douban_url = build_douban_link(douban_title, douban_year)
        except (ValueError, TypeError, AttributeError):
            pass

        return EnrichedContext(
            **ctx.model_dump(exclude={'local_meta','tmdb_meta','mediainfo','is_adult'}),
            local_meta=local_meta,
            tmdb_meta=tmdb_meta,
            mediainfo=mediainfo,
            is_adult=is_adult,
        )
