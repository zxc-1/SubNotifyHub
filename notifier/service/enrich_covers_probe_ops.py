from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, Optional, Tuple

from core.media_paths import resolve_media_dir
from domain.models import EmbyItem, LocalMeta, NfoMeta, TmdbMeta
from notifier.metadata.emby_meta import extract_local_meta
from notifier.metadata.tmdb_client import fetch_tmdb_for
from notifier.service.common import cur_settings
from notifier.service.cover_fetch import ensure_local_poster_from_cover_url
from notifier.service.emby import (
    EmbyRequestStats,
)

from . import enrich_covers_remote_ops
from .enrich_covers_shared import biz, safe_url_for_log


def _settings_bool(value: object, *, default: bool = True) -> bool:
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off", ""}:
            return False
        return bool(default)
    if value is None:
        return bool(default)
    return bool(value)


async def maybe_cache_adult_poster(
    *,
    poster_path: Optional[str],
    local_meta: LocalMeta,
    nfo_meta: Optional[NfoMeta],
    is_adult: bool,
) -> Optional[str]:
    if not (is_adult and not poster_path and getattr(local_meta, "path", None) and nfo_meta and getattr(nfo_meta, "cover_url", None)):
        return poster_path
    try:
        media_dir = resolve_media_dir(str(local_meta.path))
        if media_dir is None:
            return poster_path
        biz.info(
            "ℹ️ 成人封面增强：检测到本地无 poster，将尝试把 NFO cover_url 下载落盘为 poster.jpg。成功后后续优先走本地上传以提升稳定性。",
            媒体目录=str(media_dir),
            地址=safe_url_for_log(str(nfo_meta.cover_url)),
        )
        cached = await ensure_local_poster_from_cover_url(media_dir=media_dir, cover_url=str(nfo_meta.cover_url))
        if cached:
            biz.ok("✅ 成人封面落盘成功：已保存 poster.jpg（后续优先用本地 poster 发送）。无需操作。", 路径=str(cached)[:400])
            return cached
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        biz.warn(
            "⚠️ cover_url 落盘失败：将继续后续流程（不会中断通知）。建议检查网络/代理、封面站点可达性，以及媒体目录是否可写。",
            错误=type(exc).__name__,
            路径=str(getattr(local_meta, "path", "") or "")[:260],
            原因="cover_url 落盘异常",
            reason="cover_url_cache_failed",
            exc_info=True,
        )
    return poster_path


def log_emby_summary(stats: EmbyRequestStats) -> None:
    try:
        if int(stats.request_count) <= 0:
            return
        total_seconds = float(stats.total_ms) / 1000.0
        biz.ok(
            f"✅ Emby 请求汇总：请求数={stats.request_count} 成功={stats.success_count} "
            f"慢请求={stats.slow_count}(>{stats.slow_threshold_ms}ms) 失败={stats.fail_count} "
            f"总耗时={total_seconds:.1f}s",
            请求数=int(stats.request_count),
            成功=int(stats.success_count),
            慢请求=int(stats.slow_count),
            失败=int(stats.fail_count),
            总耗时秒=round(total_seconds, 3),
            慢阈值ms=int(stats.slow_threshold_ms),
            阶段="封面回查",
        )
    except Exception as exc:
        biz.warn_once("⚠️ 输出 Emby 请求汇总日志失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=exc)


def recompute_cover_candidates(
    *,
    local_meta: LocalMeta,
    tmdb_meta: Optional[TmdbMeta],
    nfo_meta: Optional[NfoMeta],
    is_adult: bool,
) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str]]:
    return enrich_covers_remote_ops.resolve_poster_and_fanart(local_meta, tmdb_meta, nfo_meta, is_adult, emit_trace=False)


async def try_emby_fast_probe(
    *,
    item_id: Optional[str],
    item_raw: Dict[str, Any],
    local_meta: LocalMeta,
    tmdb_meta: Optional[TmdbMeta],
    nfo_meta: Optional[NfoMeta],
    is_adult: bool,
    budget_ms: int,
) -> Optional[Tuple[Optional[str], Optional[str], Optional[str], Optional[str], LocalMeta]]:
    if not item_id:
        return None
    probe_target = getattr(local_meta, "series_id", None) or item_raw.get("SeriesId") or item_id
    try:
        from . import enrich_covers as cover_core

        probe_stats = EmbyRequestStats(slow_threshold_ms=800)
        backdrop_url, err = await asyncio.wait_for(
            cover_core._probe_emby_backdrop_url_from_images(str(probe_target), stats=probe_stats),
            timeout=max(0.05, float(budget_ms) / 1000.0),
        )
        if not backdrop_url:
            biz.detail("Emby 背景图快探测未命中：将继续尝试其它来源/进入等待窗口（如开启）。", 目标ID=str(probe_target), 原因=str(err))
            return None
        local_meta.emby_backdrop_url = backdrop_url
        biz.ok("✅ Emby 背景图快探测成功：已发现 Backdrop tag，将优先使用横图。无需操作。", 目标ID=str(probe_target), 地址=safe_url_for_log(str(backdrop_url)))
        poster_path, poster_url, fanart_path, fanart_url = recompute_cover_candidates(
            local_meta=local_meta,
            tmdb_meta=tmdb_meta,
            nfo_meta=nfo_meta,
            is_adult=is_adult,
        )
        if fanart_path or fanart_url:
            return poster_path, poster_url, fanart_path, fanart_url, local_meta
    except asyncio.TimeoutError:
        biz.detail("Emby 背景图快探测超时：将继续尝试其它来源/进入等待窗口（如开启）。", 目标ID=str(probe_target), 预算ms=budget_ms)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        biz.warn(
            "⚠️ Emby 背景图快探测异常：将忽略本次快探测并继续后续流程。"
            "建议：如频繁出现，请检查 Emby 反代/接口可用性或暂时关闭 EMBY_COVER_PROBE_IMAGES_ENABLED。",
            条目ID=item_id,
            原因="快探测异常",
            reason="emby_fast_probe_failed",
            错误=type(exc).__name__,
            exc_info=True,
        )
    return None


async def try_tmdb_fast_probe(
    *,
    item_id: Optional[str],
    item: EmbyItem,
    local_meta: LocalMeta,
    tmdb_meta: Optional[TmdbMeta],
    nfo_meta: Optional[NfoMeta],
    is_adult: bool,
    budget_ms: int,
) -> Optional[Tuple[Optional[str], Optional[str], Optional[str], Optional[str], LocalMeta, Optional[TmdbMeta]]]:
    if is_adult or tmdb_meta is not None or not item_id:
        return None
    remaining_s = max(0.0, float(budget_ms) / 1000.0)
    if remaining_s < 0.08:
        return None
    try:
        biz.detail("TMDB 快拉取：enrich 未获得 TMDB 元数据，将在预算内尝试补齐横图候选。", 预算ms=int(remaining_s * 1000), 条目ID=item_id)
        tmdb_meta2 = await asyncio.wait_for(fetch_tmdb_for(item, local_meta), timeout=remaining_s)
        if not tmdb_meta2:
            return None
        poster_path, poster_url, fanart_path, fanart_url = recompute_cover_candidates(
            local_meta=local_meta,
            tmdb_meta=tmdb_meta2,
            nfo_meta=nfo_meta,
            is_adult=is_adult,
        )
        if fanart_path or fanart_url:
            biz.ok(
                "✅ TMDB 快拉取命中 fanart：已补齐横图候选，将优先使用横图。无需操作。",
                TMDB_ID=getattr(tmdb_meta2, "tmdb_id", None),
                fanart=safe_url_for_log(str(fanart_url)) if fanart_url else "",
            )
            return poster_path, poster_url, fanart_path, fanart_url, local_meta, tmdb_meta2
    except asyncio.TimeoutError:
        biz.detail("TMDB 快拉取超时：将继续后续流程（可进入等待窗口/用 poster 兜底）。", 条目ID=item_id)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        biz.warn(
            "⚠️ TMDB 快拉取失败：将继续后续流程，不影响通知发送。建议检查 TMDB 网络/代理、API Key、以及超时配置。",
            条目ID=item_id,
            原因="TMDB 快拉取异常",
            reason="tmdb_fast_probe_failed",
            错误=type(exc).__name__,
            exc_info=True,
        )
    return None


async def run_fast_probe_if_enabled(
    *,
    settings,
    item_id: Optional[str],
    item_raw: Dict[str, Any],
    item: EmbyItem,
    local_meta: LocalMeta,
    tmdb_meta: Optional[TmdbMeta],
    nfo_meta: Optional[NfoMeta],
    is_adult: bool,
    fanart_path: Optional[str],
    fanart_url: Optional[str],
) -> Tuple[Optional[Tuple[Optional[str], Optional[str], Optional[str], Optional[str], LocalMeta]], Optional[TmdbMeta]]:
    if fanart_path or fanart_url or not _settings_bool(getattr(settings, "COVERS_FAST_PROBE_ENABLED", True), default=True):
        return None, tmdb_meta
    try:
        budget_ms = max(0, int(getattr(settings, "COVERS_FAST_PROBE_BUDGET_MS", 0) or 0))
    except (TypeError, ValueError):
        budget_ms = 0
    if budget_ms <= 0:
        return None, tmdb_meta
    biz.detail("fanart 缺失：启动快探测（不进入等待窗口前的快速兜底尝试）。", 预算ms=budget_ms, 条目ID=item_id)

    if _settings_bool(getattr(settings, "EMBY_COVER_PROBE_IMAGES_ENABLED", True), default=True):
        emby_probe_result = await try_emby_fast_probe(
            item_id=item_id,
            item_raw=item_raw,
            local_meta=local_meta,
            tmdb_meta=tmdb_meta,
            nfo_meta=nfo_meta,
            is_adult=is_adult,
            budget_ms=budget_ms,
        )
        if emby_probe_result:
            return emby_probe_result, tmdb_meta

    tmdb_probe_result = await try_tmdb_fast_probe(
        item_id=item_id,
        item=item,
        local_meta=local_meta,
        tmdb_meta=tmdb_meta,
        nfo_meta=nfo_meta,
        is_adult=is_adult,
        budget_ms=budget_ms,
    )
    if tmdb_probe_result:
        poster_path, poster_url, fanart_path, fanart_url, local_meta_final, tmdb_meta2 = tmdb_probe_result
        return (poster_path, poster_url, fanart_path, fanart_url, local_meta_final), tmdb_meta2
    return None, tmdb_meta


def build_fresh_local_meta(
    *,
    item_id: str,
    fresh_raw: Dict[str, Any],
    local_meta: LocalMeta,
    library_name: Optional[str],
) -> Optional[Tuple[EmbyItem, LocalMeta]]:
    try:
        fresh_item = EmbyItem.model_validate(fresh_raw)
    except Exception:
        biz.fail(
            "❌ [Emby Item 回查解析]失败：无法解析从 Emby 服务器回查的媒体项目数据。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
            "可能原因：Emby API 返回数据格式变更、字段缺失、或数据类型不匹配。"
            "影响：该项目的封面更新将被跳过，使用原有封面信息",
            条目ID=item_id,
            exc_info=True,
        )
        return None

    fresh_local = extract_local_meta(fresh_item, library_name)
    fresh_local.path = local_meta.path
    try:
        from . import enrich_covers as cover_core

        fresh_local.emby_primary_url = cover_core._build_emby_primary_url_for_item(fresh_raw, fresh_item, fresh_local)
    except Exception:
        biz.warn(
            "⚠️ 构建 Emby 海报 URL 失败：无法生成 Primary 图片地址，将继续后续回退逻辑。建议检查 Emby 返回字段或 URL 构建规则。",
            条目ID=item_id,
            原因="构建 Primary URL 失败",
            reason="build_emby_primary_failed",
            exc_info=True,
        )
        fresh_local.emby_primary_url = None
    try:
        from . import enrich_covers as cover_core

        fresh_local.emby_backdrop_url = cover_core._build_emby_backdrop_url_for_item(fresh_raw, fresh_item, fresh_local)
    except Exception:
        biz.warn(
            "⚠️ 构建 Emby 背景图 URL 失败：无法生成 Backdrop 地址，将继续后续回退逻辑。建议检查 Emby 返回字段或 URL 构建规则。",
            条目ID=item_id,
            原因="构建 Backdrop URL 失败",
            reason="build_emby_backdrop_failed",
            exc_info=True,
        )
        fresh_local.emby_backdrop_url = None
    if fresh_local.emby_primary_url:
        fresh_local.emby_image_url = fresh_local.emby_primary_url
    return fresh_item, fresh_local


async def wait_for_emby_fanart(
    *,
    item_id: str,
    local_meta: LocalMeta,
    item_raw: Dict[str, Any],
    tmdb_meta: Optional[TmdbMeta],
    nfo_meta: Optional[NfoMeta],
    is_adult: bool,
    library_name: Optional[str],
    poster_path: Optional[str],
    poster_url: Optional[str],
    fanart_path: Optional[str],
    fanart_url: Optional[str],
    max_wait: int,
    interval: int,
) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str], LocalMeta]:
    deadline = time.monotonic() + max_wait
    emby_stats = EmbyRequestStats(slow_threshold_ms=800)
    best_poster_path = poster_path
    best_poster_url = poster_url
    best_fanart_path = fanart_path
    best_fanart_url = fanart_url
    best_local = local_meta
    attempt = 0

    while time.monotonic() < deadline:
        attempt += 1
        biz.detail("ℹ️ 回查 Emby：尝试获取最新媒体信息以判断 fanart 是否就绪。", 尝试次数=attempt, 条目ID=item_id)
        from . import enrich_covers as cover_core

        fresh_raw, err = await cover_core._refetch_item_from_emby(item_id, stats=emby_stats)
        if not fresh_raw:
            if err in ("not_configured", "no_http", "network", "exception", "empty"):
                biz.warn(
                    "⚠️ 回查 Emby 中止：Emby 不可用或请求持续失败，将不再等待。后续将使用 poster 兜底或回退纯文本。",
                    条目ID=item_id,
                    错误=str(err),
                    原因="Emby 不可用",
                    reason="emby_refetch_abort",
                )
                break
            if time.monotonic() + interval >= deadline:
                break
            await asyncio.sleep(interval)
            continue

        fresh_meta = build_fresh_local_meta(
            item_id=item_id,
            fresh_raw=fresh_raw,
            local_meta=local_meta,
            library_name=library_name,
        )
        if fresh_meta is None:
            # 解析失败是确定性的：再问一次拿到的还是同样的数据，不等待就重试只会在超时前连续请求 Emby。
            biz.warn(
                "⚠️ 回查 Emby 中止：回查到的条目数据解析失败，再等也拿不到 fanart，将不再等待。后续将使用 poster 兜底或回退纯文本。",
                条目ID=item_id,
                原因="条目数据解析失败",
                reason="emby_refetch_unparseable",
            )
            break
        _fresh_item, fresh_local = fresh_meta
        p_path, p_url, f_path, f_url = recompute_cover_candidates(
            local_meta=fresh_local,
            tmdb_meta=tmdb_meta,
            nfo_meta=nfo_meta,
            is_adult=is_adult,
        )
        if p_path or p_url:
            best_poster_path = p_path or best_poster_path
            best_poster_url = p_url or best_poster_url
        if f_path or f_url:
            biz.ok("✅ 回查 Emby 成功获得 fanart", 条目ID=item_id, 标题=getattr(fresh_local, "title", None))
            log_emby_summary(emby_stats)
            return best_poster_path, best_poster_url, f_path, f_url, fresh_local

        best_local = fresh_local
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        await asyncio.sleep(min(float(interval), float(remaining)))

    log_emby_summary(emby_stats)
    biz.warn(
        "⚠️ 在回查窗口内仍未取得 fanart：后续将使用 poster 兜底。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
        "建议：确认 Emby 是否已为该条目生成背景图，或检查媒体源是否提供 fanart",
        最大等待秒=max_wait,
        条目ID=item_id,
        标题=getattr(local_meta, "title", None),
        原因="回查窗口内无 fanart",
        reason="emby_refetch_no_fanart",
    )
    return best_poster_path, best_poster_url, best_fanart_path, best_fanart_url, best_local


async def ensure_covers_with_optional_refetch(
    item_id: Optional[str],
    item_raw: Dict[str, Any],
    item: EmbyItem,
    local_meta: LocalMeta,
    tmdb_meta: Optional[TmdbMeta],
    nfo_meta: Optional[NfoMeta],
    is_adult: bool,
    library_name: Optional[str],
) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str], LocalMeta]:
    poster_path, poster_url, fanart_path, fanart_url = enrich_covers_remote_ops.resolve_poster_and_fanart(
        local_meta,
        tmdb_meta,
        nfo_meta,
        is_adult,
        emit_trace=True,
    )
    biz.ok(
        "✅ 选图源初始解析完成：已生成 fanart/poster 候选（仅解析，不下载）。将按策略决定是否回查 Emby。",
        有poster=bool(poster_path or poster_url),
        有fanart=bool(fanart_path or fanart_url),
        建议="若 fanart 长期缺失，可启用/调整 Emby 回查等待或补齐本地 fanart.jpg",
    )
    poster_path = await maybe_cache_adult_poster(
        poster_path=poster_path,
        local_meta=local_meta,
        nfo_meta=nfo_meta,
        is_adult=is_adult,
    )

    if fanart_path or (fanart_url and not enrich_covers_remote_ops.is_probably_invalid_emby_backdrop_url(fanart_url)):
        return poster_path, poster_url, fanart_path, fanart_url, local_meta

    if fanart_url and enrich_covers_remote_ops.is_probably_invalid_emby_backdrop_url(fanart_url):
        biz.warn(
            "⚠️ 丢弃无效的 Emby 背景图地址：Backdrop URL 缺少 tag，通常会 404。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "将继续回查 Emby 或使用 TMDB/海报兜底。",
            地址=safe_url_for_log(str(fanart_url)),
            原因="Emby Backdrop 缺 tag",
            reason="emby_backdrop_missing_tag",
        )
        fanart_url = None

    settings = cur_settings()
    fast_probe_result, tmdb_meta = await run_fast_probe_if_enabled(
        settings=settings,
        item_id=item_id,
        item_raw=item_raw,
        item=item,
        local_meta=local_meta,
        tmdb_meta=tmdb_meta,
        nfo_meta=nfo_meta,
        is_adult=is_adult,
        fanart_path=fanart_path,
        fanart_url=fanart_url,
    )
    if fast_probe_result:
        return fast_probe_result

    if not settings.EMBY_WAIT_FOR_IMAGE_ENABLED or not item_id:
        return poster_path, poster_url, fanart_path, fanart_url, local_meta

    if not settings.EMBY_BASE_URL or not settings.EMBY_API_KEY:
        biz.warn(
            "⚠️ fanart 缺失但无法回查 Emby：Emby 未配置（base_url/api_key 缺失）。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "将继续下游发送阶段用 poster 兜底。",
            原因="Emby 未配置",
            reason="emby_not_configured",
        )
        return poster_path, poster_url, fanart_path, fanart_url, local_meta

    max_wait = max(0, int(settings.EMBY_WAIT_FOR_IMAGE_MAX_WAIT))
    interval = max(1, int(settings.EMBY_WAIT_FOR_IMAGE_INTERVAL))
    if max_wait == 0:
        return poster_path, poster_url, fanart_path, fanart_url, local_meta

    biz.info(
        "ℹ️ fanart 缺失：将回查 Emby 等待背景图生成（在窗口内轮询）。若窗口结束仍无 fanart，将在发送阶段用 poster 兜底。",
        最大等待秒=max_wait,
        间隔秒=interval,
        条目ID=item_id,
        标题=getattr(local_meta, "title", None),
    )
    return await wait_for_emby_fanart(
        item_id=item_id,
        local_meta=local_meta,
        item_raw=item_raw,
        tmdb_meta=tmdb_meta,
        nfo_meta=nfo_meta,
        is_adult=is_adult,
        library_name=library_name,
        poster_path=poster_path,
        poster_url=poster_url,
        fanart_path=fanart_path,
        fanart_url=fanart_url,
        max_wait=max_wait,
        interval=interval,
    )
