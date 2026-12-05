from __future__ import annotations

import time
from typing import Optional

from core.logging import get_biz_logger, get_biz_logger_adapter
from core.metrics import metrics
from settings.runtime import get_settings

from . import automation
from .client import fetch_collection_items, fetch_text
from .models import HotlistResult
from .parser import parse_hotlist_api_items, parse_hotlist_page
from .request_control import DoubanFetchError
from .tmdb_lists import TmdbListError, fetch_tmdb_list, is_tmdb_list

logger = get_biz_logger_adapter(__name__)
biz = get_biz_logger(__name__)


def _mono() -> float:
    return float(time.monotonic())


async def _fetch_tmdb(list_key: str, count: int) -> Optional[HotlistResult]:
    start = _mono()
    try:
        result = await fetch_tmdb_list(list_key=list_key, count=count)
    except (TmdbListError, OSError, TimeoutError) as exc:
        logger.warn_once(
            f"hotlist: TMDB 榜单抓取失败：榜单={list_key}，原因={type(exc).__name__}。建议：请检查 TMDB_API_KEY 与网络；本轮保留上次快照，下次轮询自动重试。",
            exc=exc,
        )
        return None
    metrics.observe("hotlist_fetch_ms", (_mono() - start) * 1000.0)
    logger.detail(f"hotlist: TMDB 榜单抓取成功 - 榜单={list_key}, 条目数={len(result.items)}")
    return result


def _tmdb_switched_off(list_key: str) -> None:
    logger.warn_once(
        f"hotlist: TMDB 榜单没有抓取：榜单={list_key}，热榜自动化（HOTLIST_AUTOMATION_ENABLED）没打开。"
        "建议：要用 TMDB 榜单就打开它并重启；不用就退订这个榜单。本轮保留上次快照。",
        key=f"hotlist_tmdb_switched_off:{list_key}",
    )


async def fetch_and_parse_page(*, list_key: str, list_url: str, count: int = 20) -> Optional[HotlistResult]:
    lk = str(list_key or "").strip()
    lu = str(list_url or "").strip()
    if not lk or not lu:
        return None
    target_count = max(1, min(100, int(count or 20)))
    if is_tmdb_list(lk):
        return await _fetch_tmdb(lk, target_count) if automation.enabled() else _tmdb_switched_off(lk)
    settings = get_settings()
    timeout = float(getattr(settings, "HOTLIST_HTTP_TIMEOUT_SEC", getattr(settings, "DOUBAN_HTTP_TIMEOUT_SEC", 15)) or 15)
    try:
        start = _mono()
        status, data, _snip = await fetch_collection_items(list_key=lk, start=0, count=target_count, list_url=lu)
        metrics.observe("hotlist_fetch_ms", (_mono() - start) * 1000.0)
        if 200 <= int(status) < 300 and data is not None:
            result = parse_hotlist_api_items(list_key=lk, list_url=lu, data=data, start=0)
            logger.detail(f"hotlist: API 抓取成功 - 榜单={lk}, 条目数={len(list(result.items or []))}, 标题={result.list_title or ''}")
            return result
        logger.detail(f"hotlist: API 返回异常状态 - 榜单={lk}, 状态码={status}")
    except DoubanFetchError:
        raise
    except Exception as exc:
        logger.warn_once(
            f"hotlist: API 抓取失败：榜单={lk}，原因={type(exc).__name__}。建议：请检查网络/代理配置与目标站点可用性，系统将自动重试并降级到 HTML 抓取。",
            exc=exc,
        )
    try:
        start = _mono()
        html = await fetch_text(lu, timeout=timeout)
        metrics.observe("hotlist_fetch_ms", (_mono() - start) * 1000.0)
        if not html:
            logger.detail(f"hotlist: HTML 内容为空 - 榜单={lk}, URL={lu}")
            return None
        result = parse_hotlist_page(lu, html)
        logger.detail(f"hotlist: HTML 解析成功 - 榜单={lk}, 条目数={len(list(result.items or []))}, 标题={result.list_title or ''}")
        return result
    except DoubanFetchError:
        raise
    except Exception as exc:
        logger.warn_once(
            f"hotlist: HTML 解析失败：榜单={lk}，原因={type(exc).__name__}。建议：请检查目标页面结构是否变更；如频繁出现可更新解析器或暂时关闭该榜单。",
            exc=exc,
        )
        return None


__all__ = ["fetch_and_parse_page"]
