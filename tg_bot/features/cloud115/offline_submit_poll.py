from __future__ import annotations

"""Best-effort queue confirmation for Cloud115 offline tasks.

When `CLOUD115_POLL_ON_SUBMIT` is enabled, after creating offline tasks we poll
Cloud115's task list once to:

- confirm tasks were registered
- enrich placeholder titles when possible

This module is best-effort: failures should not block submission.
"""

import asyncio
from typing import Any, Dict, List, Optional

from core.logging import get_biz_logger
from integrations.cloud115.client import Cloud115Client

from .extract import _decode_wrapped_link, _normalize_url, _offline_key
from .offline_submit_resp import deep_walk, extract_title_from_resp

biz = get_biz_logger(__name__)


def _extract_task_url_from_task(task: Dict[str, Any]) -> str:
    """Best-effort: extract original url/link from a 115 task dict."""
    for k in ("url", "link", "source_url", "src_url", "origin_url", "original_url"):
        v = task.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    for v in task.values():
        if isinstance(v, str) and v.strip():
            s = v.strip()
            low = s.lower()
            if low.startswith(
                (
                    "magnet:",
                    "ed2k://",
                    "http://",
                    "https://",
                    "ftp://",
                    "thunder://",
                    "qqdl://",
                    "flashget://",
                )
            ):
                return s
    return ""


def _is_placeholder_title(t: str) -> bool:
    t = (t or "").strip().lower()
    return (not t) or t in {"magnet", "ed2k", "link", "url", "unknown", "未命名", "（未命名）"}


def _best_task_title(task: Dict[str, Any]) -> str:
    t = extract_title_from_resp(task)
    if t and not _is_placeholder_title(t):
        return t.strip()
    for k in ("file_name", "task_name", "name", "title"):
        v = task.get(k)
        if isinstance(v, str) and v.strip() and not _is_placeholder_title(v):
            return v.strip()
    return ""


async def poll_tasks(cl: Cloud115Client, tries: int = 3, interval: float = 2.0) -> List[Dict[str, Any]]:
    """Poll 115 offline task list and return a list of task dicts (best-effort)."""
    last_tasks: List[Dict[str, Any]] = []
    for i in range(max(1, int(tries or 1))):
        try:
            resp = await cl.fetch_task_list(page=1)
        except Exception:
            if i == 0:
                biz.detail("cloud115: 轮询期间获取任务列表失败", exc_info=True)
            resp = None

        tasks: List[Dict[str, Any]] = []
        for node in deep_walk(resp):
            if isinstance(node, list) and node and all(isinstance(x, dict) for x in node[:5]):
                tasks = [x for x in node if isinstance(x, dict)]
                break
        if tasks:
            last_tasks = tasks
            break
        await asyncio.sleep(interval)
    return last_tasks


def enrich_succeeded_from_tasks(succeeded: List[Dict[str, str]], tasks: List[Dict[str, Any]]) -> int:
    """Update succeeded[*]['title'] from polled tasks when current title is placeholder.

    Returns number of items updated.
    """
    if not succeeded or not tasks:
        return 0

    by_key: Dict[str, str] = {}
    for t in tasks:
        url0 = _extract_task_url_from_task(t)
        if not url0:
            continue
        dec = _decode_wrapped_link(url0)
        if dec:
            url0 = dec
        key = _offline_key(_normalize_url(url0) or url0)
        if not key:
            continue
        tt = _best_task_title(t)
        if not tt:
            continue
        prev = by_key.get(key)
        if not prev or len(tt) > len(prev):
            by_key[key] = tt

    if not by_key:
        return 0

    updated = 0
    for it in succeeded:
        u = str(it.get("url") or "").strip()
        if not u:
            continue
        key = str(it.get("key") or "").strip() or _offline_key(str(it.get("submit_url") or u))
        cur = str(it.get("title") or "").strip()
        if _is_placeholder_title(cur):
            nt = by_key.get(key)
            if nt:
                it["title"] = nt
                updated += 1
    return updated


async def poll_confirm(
    cl: Cloud115Client,
    *,
    succeeded: Optional[List[Dict[str, str]]] = None,
    tries: int = 3,
    interval: float = 2.0,
) -> str:
    """Poll once and return a human-facing confirmation string."""
    tasks = await poll_tasks(cl, tries=tries, interval=interval)
    if not tasks:
        return "🔎 队列确认：暂未能读取到离线任务列表（可能网络/接口延迟）。"

    updated = 0
    try:
        if succeeded is not None:
            updated = enrich_succeeded_from_tasks(succeeded, tasks)
    except Exception:
        biz.detail("cloud115: 从任务列表丰富成功项失败", exc_info=True)

    if updated > 0:
        return f"🔎 队列确认：已读取到离线任务列表（补全标题：{updated}）。"
    return "🔎 队列确认：已读取到离线任务列表。"


__all__ = [
    "poll_tasks",
    "enrich_succeeded_from_tasks",
    "poll_confirm",
]
