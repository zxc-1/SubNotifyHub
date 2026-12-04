from __future__ import annotations

import asyncio
import random
from typing import Any, Optional

from core.logging import get_biz_logger
from settings.runtime import get_settings

from . import automation
from .models import HotlistResult
from .poller_flow import fetch_and_parse_page as _fetch_and_parse_page
from .poller_flow import run_process_one_list
from .store import list_distinct_list_keys, list_subscribers

biz = get_biz_logger(__name__)


async def fetch_and_parse_page(*, list_key: str, list_url: str, count: int = 20) -> Optional[HotlistResult]:
    return await _fetch_and_parse_page(list_key=list_key, list_url=list_url, count=count)


async def process_one_list(*, list_key: str, list_url: str, task_registry: Any = None) -> None:
    await run_process_one_list(list_key=list_key, list_url=list_url, task_registry=task_registry)


async def _poll_every_list(*, stop_evt: asyncio.Event, task_registry: Any) -> None:
    for list_key in list_distinct_list_keys():
        if stop_evt.is_set():
            break
        try:
            subs = list_subscribers(list_key)
            list_url = str(subs[0].get("list_url") or "") if subs else ""
            await process_one_list(list_key=list_key, list_url=list_url, task_registry=task_registry)
        except Exception as e:
            biz.warn(
                "处理榜单失败：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                榜单=list_key,
                原因=f"{type(e).__name__}: {str(e)[:100]}",
            )


async def run_poll_loop(*, stop_evt: asyncio.Event, task_registry: Any = None) -> None:
    while not stop_evt.is_set():
        settings = get_settings()
        if not bool(getattr(settings, "HOTLIST_ENABLED", True)):
            return
        interval = float(getattr(settings, "HOTLIST_POLL_INTERVAL_SEC", 3600) or 3600)
        raw_jitter_ratio = getattr(settings, "HOTLIST_POLL_JITTER_RATIO", 0.10)
        jitter_ratio = 0.10 if raw_jitter_ratio is None else float(raw_jitter_ratio)
        try:
            # One pass over every list shares the automatic creation cap.
            with automation.poll_round():
                await _poll_every_list(stop_evt=stop_evt, task_registry=task_registry)
        except Exception as e:
            biz.warn("轮询循环异常：详情见字段。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。", 原因=f"{type(e).__name__}: {str(e)[:100]}")
        if stop_evt.is_set():
            break
        jitter = interval * jitter_ratio
        sleep_s = interval + (random.random() * 2 - 1) * jitter
        try:
            await asyncio.wait_for(stop_evt.wait(), timeout=max(1.0, sleep_s))
        except asyncio.TimeoutError:
            pass
