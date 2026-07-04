"""Cloud115 offline queue overview helpers.

Responsibilities:
- fetch offline task list
- build human-readable overview text

The Telegram command handler in :mod:`commands` can call into this module.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from core.logging import get_biz_logger
from integrations.cloud115.client import Cloud115Client
from ports.settings_provider import get_settings
from ports.tg_bot_api import tg_send_message
from tg_bot.common.outmsg import user_error_text

biz = get_biz_logger(__name__)


def _extract_tasks(resp: object) -> List[Dict]:
    """Best-effort extract task list from Cloud115 API response."""
    if not isinstance(resp, dict):
        return []
    tasks = None
    for k in ("tasks", "list", "data"):
        v = resp.get(k)
        if isinstance(v, list):
            tasks = v
            break
        if isinstance(v, dict):
            for kk in ("tasks", "list", "data"):
                vv = v.get(kk)
                if isinstance(vv, list):
                    tasks = vv
                    break
        if tasks is not None:
            break
    return tasks or []


def _summarize_tasks(tasks: List[Dict], *, limit: int = 200) -> str:
    total = len(tasks)
    stat: Dict[str, int] = {}
    for t in tasks[: max(0, int(limit or 200))]:
        item = t if isinstance(t, dict) else {}
        st = str(item.get("status") or item.get("state") or "").strip() or "unknown"
        stat[st] = stat.get(st, 0) + 1

    parts = [f"📥 离线任务概览\n总数：{total}"]
    if stat:
        top = sorted(stat.items(), key=lambda x: x[1], reverse=True)[:6]
        parts.append("状态：" + ", ".join([f"{k}×{v}" for k, v in top]))
    return "\n".join(parts)


async def show_queue_overview(chat_id: int, *, cookie: Optional[str] = None) -> None:
    """Send a short overview of current offline queue to TG."""
    s = get_settings()
    ck = (cookie or str(getattr(s, "CLOUD115_COOKIE", "") or "")).strip()
    if not ck:
        await tg_send_message(chat_id, "❌ 未配置 CLOUD115_COOKIE，请先 /115login 扫码登录")
        return

    cl = Cloud115Client(ck)
    try:
        resp = await cl.fetch_task_list(page=1)
    except Exception as e:
        biz.warn("⚠️ 获取离线任务列表失败：无法从 115 拉取任务列表。建议检查 cookie 有效性与网络连通性。", 错误=str(e), exc_info=True)
        await tg_send_message(chat_id, user_error_text("获取离线任务", e))
        return
    finally:
        try:
            await cl.close()
        except (RuntimeError, OSError) as e:
            biz.detail(
                "ℹ️ [Cloud115 客户端关闭]失败：无法正常关闭 Cloud115 HTTP 客户端连接。"
                "可能原因：连接已断开、网络异常、或客户端状态异常。"
                "影响：可能导致连接泄漏，但不影响任务查询结果",
                reason=type(e).__name__,
            )

    tasks = _extract_tasks(resp)
    await tg_send_message(chat_id, _summarize_tasks(tasks))


__all__ = ["show_queue_overview", "_extract_tasks", "_summarize_tasks"]
