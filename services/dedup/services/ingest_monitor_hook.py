"""把 Emby 新入库事件接到入库监控。

webhook 入队成功后调用 :func:`schedule_ingest_monitor`：只挑"新入库"事件，放到后台任务里调用
:meth:`IngestMonitor.on_media_added`。不等待结果，不阻塞 webhook 响应和普通入库通知；
入库监控自身出错只记日志，不影响通知流程。
"""

from __future__ import annotations

import asyncio
from typing import Any, Optional

from core.logging import get_biz_logger
from core.media_identity import normalize_event
from core.task_registry import create_task_logged

biz = get_biz_logger(__name__)

# Emby 原生 webhook 的 library.new，以及插件 / 旧版通知用的 ItemAdded（normalize_event 后的写法）。
# ItemUpdated / library.deleted / 播放类事件都不是新文件入库，不进入库监控。
_NEW_ITEM_EVENTS = frozenset({"library.new", "librarynew", "itemadded"})

# 后台待处理事件上限：整库导入时 Emby 会连续推送大量事件，超出后丢弃并告警，不无限堆积任务。
MAX_PENDING_EVENTS = 1000

_pending: set[asyncio.Task[None]] = set()


def is_new_item_event(payload: Any) -> bool:
    if not isinstance(payload, dict):
        return False
    raw = payload.get("Event") or payload.get("event") or payload.get("NotificationType") or payload.get("notificationType") or ""
    return normalize_event(raw) in _NEW_ITEM_EVENTS


async def _run_ingest_monitor(payload: dict[str, Any]) -> None:
    try:
        from .ingest_monitor import get_ingest_monitor

        await get_ingest_monitor().on_media_added(payload)
    except Exception as exc:
        biz.warn(
            "⚠️ 入库监控处理失败：本条入库事件未做重复检测，普通入库通知不受影响。建议：查看错误详情，检查媒体管理的监控日志库是否可读写。",
            错误=type(exc).__name__,
            exc_info=True,
        )


def schedule_ingest_monitor(payload: Any) -> Optional[asyncio.Task[None]]:
    """webhook 入队成功后调用：新入库事件交给后台入库监控，其余事件直接忽略。从不抛异常。"""
    if not is_new_item_event(payload):
        return None
    try:
        return _schedule(payload)
    except Exception as exc:
        biz.warn(
            "⚠️ 入库监控未能启动：本条入库事件已跳过重复检测，普通入库通知不受影响。建议：查看错误详情。",
            错误=type(exc).__name__,
            exc_info=True,
        )
        return None


def _schedule(payload: dict[str, Any]) -> Optional[asyncio.Task[None]]:
    loop = asyncio.get_running_loop()
    # 清掉已完成、或属于已关闭事件循环的旧任务，避免计数虚高。
    for task in [t for t in _pending if t.done() or t.get_loop() is not loop]:
        _pending.discard(task)
    if len(_pending) >= MAX_PENDING_EVENTS:
        biz.warn(
            "⚠️ 入库监控积压已满：本条入库事件已跳过重复检测，普通入库通知不受影响。建议：等待整库导入结束后，用媒体管理的手动扫描补查重复。",
            待处理=len(_pending),
            上限=MAX_PENDING_EVENTS,
            reason="ingest_monitor_backlog_full",
        )
        return None
    task = create_task_logged(_run_ingest_monitor(payload), name="dedup_ingest_monitor", log=biz)
    _pending.add(task)
    task.add_done_callback(_pending.discard)
    return task


async def shutdown_pending_events() -> None:
    """停服：取消还在后台判重的入库事件并等它们退出（别的事件循环里的任务已经跑不了，直接丢掉）。"""
    loop = asyncio.get_running_loop()
    tasks = [task for task in _pending if not task.done() and task.get_loop() is loop]
    _pending.clear()
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
