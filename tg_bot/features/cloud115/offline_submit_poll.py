"""Best-effort queue confirmation for Cloud115 offline tasks.

When `CLOUD115_POLL_ON_SUBMIT` is enabled, after creating offline tasks we poll
Cloud115's task list once to:

- confirm tasks were registered
- enrich placeholder titles when possible

This module is best-effort: failures should not block submission.
"""

from __future__ import annotations

import asyncio
from importlib import import_module
from types import ModuleType
from typing import Any, Dict, List, Optional

from core.logging import get_biz_logger
from integrations.cloud115.client import Cloud115Client

from .extract import _decode_wrapped_link, _normalize_url, _offline_key

biz = get_biz_logger(__name__)


def _resp_module() -> ModuleType:
    return import_module("tg_bot.features.cloud115.offline_submit_resp")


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
    t = _resp_module().extract_title_from_resp(task)
    if t and not _is_placeholder_title(t):
        return t.strip()
    for k in ("file_name", "task_name", "name", "title"):
        v = task.get(k)
        if isinstance(v, str) and v.strip() and not _is_placeholder_title(v):
            return v.strip()
    return ""


def _build_task_title_index(tasks: List[Dict[str, Any]]) -> Dict[str, str]:
    by_key: Dict[str, str] = {}
    for task in tasks:
        task_url = _extract_task_url_from_task(task)
        if not task_url:
            continue
        decoded = _decode_wrapped_link(task_url)
        if decoded:
            task_url = decoded
        key = _offline_key(_normalize_url(task_url) or task_url)
        if not key:
            continue
        title = _best_task_title(task)
        if not title:
            continue
        prev = by_key.get(key)
        if not prev or len(title) > len(prev):
            by_key[key] = title
    return by_key


def _apply_task_title_index(succeeded: List[Dict[str, str]], by_key: Dict[str, str]) -> int:
    updated = 0
    for item in succeeded:
        url = str(item.get("url") or "").strip()
        if not url:
            continue
        key = str(item.get("key") or "").strip() or _offline_key(str(item.get("submit_url") or url))
        current = str(item.get("title") or "").strip()
        if _is_placeholder_title(current):
            new_title = by_key.get(key)
            if new_title:
                item["title"] = new_title
                updated += 1
    return updated


async def poll_tasks(cl: Cloud115Client, tries: int = 3, interval: float = 2.0) -> List[Dict[str, Any]]:
    """Poll 115 offline task list and return a list of task dicts (best-effort)."""
    last_tasks: List[Dict[str, Any]] = []
    attempts = max(1, int(tries or 1))
    for i in range(attempts):
        try:
            resp = await cl.fetch_task_list(page=1)
        except Exception as e:
            if i == 0:
                biz.warn_once("cloud115: 轮询期间获取任务列表失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)
            resp = None

        tasks: List[Dict[str, Any]] = []
        for node in _resp_module().deep_walk(resp):
            if isinstance(node, list) and node and all(isinstance(x, dict) for x in node[:5]):
                tasks = [x for x in node if isinstance(x, dict)]
                break
        if tasks:
            last_tasks = tasks
            break
        if i < attempts - 1:
            await asyncio.sleep(interval)
    return last_tasks


def enrich_succeeded_from_tasks(succeeded: List[Dict[str, str]], tasks: List[Dict[str, Any]]) -> int:
    """Update succeeded[*]['title'] from polled tasks when current title is placeholder.

    Returns number of items updated.
    """
    if not succeeded or not tasks:
        return 0
    by_key = _build_task_title_index(tasks)
    if not by_key:
        return 0
    return _apply_task_title_index(succeeded, by_key)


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
    except Exception as e:
        biz.warn_once("cloud115: 从任务列表丰富成功项失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)

    if updated > 0:
        return f"🔎 队列确认：已读取到离线任务列表（补全标题：{updated}）。"
    return "🔎 队列确认：已读取到离线任务列表。"


__all__ = [
    "poll_tasks",
    "enrich_succeeded_from_tasks",
    "poll_confirm",
]
