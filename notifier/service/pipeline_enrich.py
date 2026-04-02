from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Optional

from core.logging import get_biz_logger
from core.metrics import metrics
from domain.events import EnrichedContext, MetaContext
from domain.models import TmdbMeta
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


def _resolution_label_from_height(height: int | None) -> Optional[str]:
    if height is None:
        return None
    try:
        if height >= 2000:
            return "4K"
        if height >= 1000:
            return "1080p"
        return f"{height}p"
    except (ValueError, TypeError):
        return None


async def _start_optional_enrich_tasks(
    *,
    path: Optional[str],
    item,
    local_meta,
    is_adult: bool,
) -> tuple[asyncio.Task | None, asyncio.Task | None]:
    mediainfo_task: asyncio.Task | None = None
    tmdb_task: asyncio.Task | None = None
    if not path:
        biz.info(
            "ℹ️ MediaInfo 已跳过：缺少媒体文件路径，无法读取技术信息。不影响通知发送，但分辨率/音轨等信息可能缺失。",
            原因="无路径",
            reason="mediainfo_skip_no_path",
        )
    else:
        biz.info(
            "ℹ️ 加载 MediaInfo：将从媒体文件提取编码/分辨率/字幕等技术参数。失败将自动跳过。",
            路径=str(path)[:260],
        )
        mediainfo_task = asyncio.create_task(asyncio.to_thread(load_mediainfo_with_wait, Path(path)))

    if is_adult:
        biz.info(
            "ℹ️ TMDB 已跳过：成人内容默认不拉取 TMDB 元数据。将仅使用 Emby/NFO/本地文件作为信息与图片来源。",
            原因="成人内容",
            reason="tmdb_skip_adult",
        )
    else:
        biz.info(
            "ℹ️ 获取 TMDB 信息：将拉取海报/背景图与补充元数据。失败将自动降级。",
            标题=getattr(local_meta, "title", None) or getattr(item, "Name", None),
        )
        tmdb_task = asyncio.create_task(fetch_tmdb_for(item, local_meta))
    return mediainfo_task, tmdb_task


async def _await_mediainfo_result(task: asyncio.Task | None, path: Optional[str]):
    if task is None:
        return None
    try:
        mediainfo = await task
        biz.ok(
            "✅ 加载 MediaInfo 完成：已获取技术参数（若为空则表示未能解析）。无需操作。",
            是否成功=bool(mediainfo),
        )
        return mediainfo
    except Exception as exc:
        biz.warn(
            "⚠️ 加载 MediaInfo 失败：将继续后续流程，不影响通知发送。建议检查 mediainfo 依赖是否安装、文件是否可读、以及超时配置。",
            路径=str(path)[:260],
            错误类型=categorize_exc(exc),
            原因="MediaInfo 失败",
            reason="mediainfo_failed",
            exc=exc,
        )
        return None


async def _await_tmdb_result(task: asyncio.Task | None, local_meta):
    if task is None:
        return None
    try:
        tmdb_meta = await task
        biz.ok(
            "✅ 获取 TMDB 完成：已获得 TMDB 元数据（若为空则表示未匹配）。无需操作。",
            是否匹配=bool(tmdb_meta),
            TMDB_ID=getattr(tmdb_meta, "tmdb_id", None) if tmdb_meta else None,
        )
    except Exception as exc:
        biz.warn(
            "⚠️ 获取 TMDB 失败：将继续后续流程，不影响通知发送。建议检查 TMDB 网络/代理、API Key、以及超时配置。",
            错误类型=categorize_exc(exc),
            原因="TMDB 失败",
            reason="tmdb_failed",
            exc=exc,
        )
        return None

    try:
        if tmdb_meta:
            _fill_actors_from_tmdb(local_meta, tmdb_meta)
    except (AttributeError, TypeError, ValueError) as exc:
        biz.warn(
            "⚠️ TMDB 演员合并失败：将跳过演员补全，不影响通知发送。建议检查 TMDB 返回字段与合并逻辑。",
            原因="TMDB 演员合并异常",
            reason="tmdb_fill_actors_failed",
            exc=exc,
        )
    return tmdb_meta


def _apply_language_and_region(local_meta, tmdb_meta, mediainfo, nfo_meta, item_raw):  # type: ignore[no-untyped-def]
    try:
        lang = _guess_language(local_meta, tmdb_meta, mediainfo, item_raw)
        if lang:
            local_meta.language = lang
    except (ValueError, TypeError, AttributeError) as exc:
        biz.warn(
            "⚠️ 推断语言失败：将使用默认/未知语言，不影响通知发送。建议检查 mediainfo/TMDB/Emby 字段是否为空或格式异常。",
            原因="语言推断异常",
            reason="guess_language_failed",
            exc=exc,
        )

    try:
        region_bucket = _guess_region_bucket(local_meta, tmdb_meta, nfo_meta, item_raw)
        if region_bucket:
            local_meta.region_bucket = region_bucket
    except (ValueError, TypeError, AttributeError) as exc:
        biz.warn(
            "⚠️ 推断地区失败：将使用默认/未知地区，不影响通知发送。建议检查 NFO/TMDB/Emby 字段是否为空或格式异常。",
            原因="地区推断异常",
            reason="guess_region_failed",
            exc=exc,
        )

    biz.ok(
        "✅ 推断语言和地区完成：已填充模板所需字段（缺失则保持为空）。无需操作。",
        语言=getattr(local_meta, "language", None),
        地区=getattr(local_meta, "region_bucket", None),
    )


def _guess_resolution_height(mediainfo, item_raw, path: Optional[str]) -> int | None:  # type: ignore[no-untyped-def]
    height = None
    if mediainfo is not None and getattr(mediainfo, "video", None) is not None:
        try:
            height = mediainfo.video.height
        except (AttributeError, TypeError):
            height = None
    if height is None:
        height = _guess_resolution_from_item_raw(item_raw)
    if height is None and path:
        height = _guess_resolution_from_path(path)
    return height


def _apply_resolution(local_meta, mediainfo, item_raw, path: Optional[str]) -> None:  # type: ignore[no-untyped-def]
    try:
        local_meta.resolution = _resolution_label_from_height(_guess_resolution_height(mediainfo, item_raw, path))
    except (ValueError, TypeError, AttributeError) as exc:
        biz.warn(
            "⚠️ 推断分辨率失败：将使用默认/未知分辨率，不影响通知发送。建议检查 mediainfo 输出与文件命名是否包含分辨率信息。",
            原因="分辨率推断异常",
            reason="guess_resolution_failed",
            exc=exc,
        )
    biz.ok(
        "✅ 推断分辨率完成：已尽力解析分辨率字段（缺失则保持为空）。无需操作。",
        分辨率=getattr(local_meta, "resolution", None),
    )


def _apply_douban_url(local_meta, tmdb_meta) -> None:  # type: ignore[no-untyped-def]
    try:
        if not local_meta.douban_url:
            if local_meta.media_type in ("Episode", "Season", "Series") and local_meta.series_name:
                douban_title = local_meta.series_name
            else:
                douban_title = getattr(local_meta, "title", None) or (tmdb_meta.title if tmdb_meta else None)
            douban_year = getattr(local_meta, "year", None) or (tmdb_meta.year if tmdb_meta else None)
            local_meta.douban_url = build_douban_link(douban_title, douban_year)
    except (ValueError, TypeError, AttributeError) as exc:
        biz.warn(
            "⚠️ 生成豆瓣链接失败：将跳过豆瓣链接，不影响通知发送。建议检查标题/年份字段是否为空或包含特殊字符。",
            原因="豆瓣链接生成异常",
            reason="douban_link_failed",
            exc=exc,
        )
    biz.ok(
        "✅ 生成豆瓣链接完成：已填充 douban_url（若为空则表示未生成）。无需操作。",
        douban_url=str(getattr(local_meta, "douban_url", "") or "")[:260],
    )


async def enrich(ctx: MetaContext) -> EnrichedContext:
    """enrich: adult detect + mediainfo + tmdb + language/region + derived fields."""
    with biz.entry(domain="通知流水线", action="丰富元数据", group_title="丰富元数据"):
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
            biz.warn(
                "⚠️ 成人内容识别失败：发生异常，将默认按非成人处理以保证流程继续。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                "建议检查成人识别规则/输入字段是否为空或格式异常。",
                阶段="丰富元数据",
                原因="成人识别异常",
                reason="adult_detect_failed",
                exc=exc,
            )
            is_adult = False
        local_meta.is_adult = is_adult

        biz.ok(
            "✅ 成人内容识别完成：已确定后续数据源策略。无需操作。",
            是否成人=bool(is_adult),
            策略=("跳过 TMDB" if is_adult else "启用 TMDB"),
        )
        metrics.inc("content_adult" if is_adult else "content_non_adult")

        # 5) mediainfo（放到线程池里执行，避免阻塞事件循环）
        biz.step("加载 MediaInfo", i=2, total=6)
        # 6) TMDB（AV 不需要 TMDB）
        biz.step("获取 TMDB 信息", i=3, total=6)
        mediainfo_task, tmdb_task = await _start_optional_enrich_tasks(
            path=path,
            item=item,
            local_meta=local_meta,
            is_adult=is_adult,
        )

        # ---- 等待并收集并行任务结果（保持原有降级行为）----
        mediainfo = await _await_mediainfo_result(mediainfo_task, path)
        tmdb_meta: Optional[TmdbMeta] = await _await_tmdb_result(tmdb_task, local_meta)
        # 7) 语言 + 地区桶（用于模板）
        biz.step("推断语言和地区", i=4, total=6)
        _apply_language_and_region(local_meta, tmdb_meta, mediainfo, nfo_meta, item_raw)

        # 8) 分辨率
        biz.step("推断分辨率", i=5, total=6)
        _apply_resolution(local_meta, mediainfo, item_raw, path)

        # 9) 豆瓣链接
        biz.step("生成豆瓣链接", i=6, total=6)
        _apply_douban_url(local_meta, tmdb_meta)

        return EnrichedContext(
            **ctx.model_dump(exclude={"local_meta", "tmdb_meta", "mediainfo", "is_adult"}),
            local_meta=local_meta,
            tmdb_meta=tmdb_meta,
            mediainfo=mediainfo,
            is_adult=is_adult,
        )
