from __future__ import annotations

import asyncio
import logging
from core.logging import get_biz_logger

from core.task_registry import TaskRegistry
from ports.settings_provider import get_settings
from settings.timeouts import TimeoutCategory, get_timeout
from tg_bot.infra.polling import run_polling

biz = get_biz_logger(__name__)


class TgPollingService:
    """Start/stop Telegram polling mode as a managed background service.

    This is *bot interface* functionality, so it lives under ``tg_bot`` and not
    under ``core``.
    """

    name = "tg_polling"

    def __init__(self, *, registry: TaskRegistry) -> None:
        self._reg = registry
        self._stop_evt: asyncio.Event | None = None
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        s = get_settings()
        mode = str(getattr(s, "TG_BOT_MODE", "") or "").strip().lower()
        if mode not in {"polling", "poll"}:
            return

        token = str(getattr(s, "TG_BOT_TOKEN", "") or "").strip()
        if not token:
            # TG bot can still run webhook mode without token at startup; skip.
            return

        stop_evt = asyncio.Event()
        self._stop_evt = stop_evt
        # NOTE: run_polling reads token/mode/enabled from settings (same as v1.5.8).
        # The previous call used stop_evt/token keyword args that don't match the
        # actual run_polling(stop_event) signature, causing:
        #   TypeError: run_polling() got an unexpected keyword argument 'stop_evt'
        self._task = await self._reg.create_task(run_polling(stop_evt), name=self.name)

    async def stop(self) -> None:
        try:
            if self._stop_evt is not None:
                self._stop_evt.set()
        except Exception:
            biz.detail(
                "ℹ️ 设置停止事件时发生异常：无法正常触发轮询停止信号。"
                "可能原因：事件对象状态异常或已被销毁。"
                "影响：轮询可能无法正常停止，将尝试强制取消",
                exc_info=True,
            )
            pass

        t = self._task
        if not t:
            return
        try:
            await asyncio.wait_for(t, timeout=get_timeout(TimeoutCategory.TASK_LONG))
        except asyncio.TimeoutError:
            try:
                t.cancel()
            except Exception:
                biz.detail(
                    "ℹ️ 取消轮询任务时发生异常：无法强制取消轮询任务。"
                    "可能原因：任务已完成或事件循环异常。"
                    "影响：可能存在资源泄漏",
                    exc_info=True,
                )
                pass
        except Exception:
            # suppressed
            biz.detail(
                "ℹ️ 等待轮询任务完成时发生异常：任务可能未正常结束。"
                "可能原因：任务内部发生未捕获的异常。"
                "影响：轮询服务状态可能不一致",
                exc_info=True,
            )
            pass
