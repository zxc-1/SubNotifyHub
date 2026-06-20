from __future__ import annotations

import asyncio

from core.bool_flags import parse_bool_flag
from core.logging import get_biz_logger
from core.task_registry import TaskRegistry
from ports.settings_provider import get_settings
from settings.timeouts import TimeoutCategory, get_timeout
from tg_bot.infra.polling import run_polling

biz = get_biz_logger(__name__)


def _current_task_is_cancelling() -> bool:
    current = asyncio.current_task()
    if current is None:
        return False
    return bool(current.cancelling())


class TgPollingService:
    """Managed Telegram polling loop.

    Important:
    - Must be **idempotent**: calling start() twice must not spawn 2 loops.
    - Inbound is treated as the "enable" switch. When disabled, the service
      should not run (so we avoid duplicate getUpdates across mis-wired callers).
    """

    name = "tg_polling"

    def __init__(self, *, registry: TaskRegistry) -> None:
        self._reg = registry
        self._stop_evt: asyncio.Event | None = None
        self._task: asyncio.Task | None = None

    def _is_running(self) -> bool:
        t = self._task
        return bool(t is not None and hasattr(t, "done") and (not t.done()))

    async def start(self) -> None:
        # Idempotent: do nothing if already running.
        if self._is_running():
            biz.info("ℹ️ Telegram 轮询已在运行：检测到已有轮询任务在执行。无需重复启动，无需操作。")
            return

        s = get_settings()
        mode = str(getattr(s, "TG_BOT_MODE", "") or "").strip().lower()
        enabled = parse_bool_flag(getattr(s, "TG_BOT_INBOUND_ENABLED", False), default=False)
        token = str(getattr(s, "TG_BOT_TOKEN", "") or "").strip()

        if mode not in {"polling", "poll"}:
            biz.info(
                "ℹ️ Telegram 轮询已跳过：当前 TG_BOT_MODE 不是 polling（mode=%s）。如需轮询请设置 TG_BOT_MODE=polling，否则无需操作。",
                mode,
                mode=mode,
            )
            return
        if not enabled:
            biz.info("ℹ️ Telegram 轮询已跳过：入站功能已禁用（TG_BOT_INBOUND_ENABLED=false）。如需接收消息请启用入站，否则无需操作。")
            return
        if not token:
            biz.warn("⚠️ Telegram 轮询无法启动：未配置 TG_BOT_TOKEN。请配置 TG_BOT_TOKEN 后重启服务或热重载。")
            return

        stop_evt = asyncio.Event()
        self._stop_evt = stop_evt

        # run_polling reads token/mode/enabled from settings; stop_evt is the only arg.
        coro = run_polling(stop_evt)
        try:
            self._task = await self._reg.create_task(coro, name=self.name)
        except Exception:
            self._task = None
            self._stop_evt = None
            close = getattr(coro, "close", None)
            if callable(close):
                close()
            raise
        biz.ok(
            "✅ Telegram 轮询已启动：轮询任务已创建并开始拉取更新（mode=%s）。无需操作。",
            mode,
            mode=mode,
        )

    async def stop(self) -> None:  # noqa: C901  # modularity: ignore
        # Idempotent: if not running, just clear state.
        t = self._task
        if t is None:
            self._task = None
            self._stop_evt = None
            biz.info("ℹ️ Telegram 轮询无需停止：当前未检测到运行中的轮询任务。无需操作。")
            return

        def _task_done() -> bool:
            try:
                return bool(t.done())
            except Exception:
                return False

        try:
            if self._stop_evt is not None:
                self._stop_evt.set()
        except Exception:
            biz.warn(
                "⚠️ Telegram 轮询停止信号失败：无法触发 stop_event，将尝试强制取消任务。建议检查事件循环/任务状态。",
                exc_info=True,
            )

        stopped = False
        try:
            try:
                await asyncio.wait_for(t, timeout=get_timeout(TimeoutCategory.TASK_LONG))
            except asyncio.CancelledError:
                if _current_task_is_cancelling():
                    raise
                pass
            except asyncio.TimeoutError:
                try:
                    t.cancel()
                    await asyncio.wait_for(t, timeout=2.0)
                except asyncio.CancelledError:
                    if _current_task_is_cancelling():
                        raise
                    pass
                except Exception:
                    biz.warn(
                        "⚠️ Telegram 轮询强制取消失败：任务可能未及时结束，可能存在资源占用。建议检查事件循环与任务泄漏。",
                        exc_info=True,
                    )
            except Exception:
                biz.warn(
                    "⚠️ Telegram 轮询停止等待异常：任务可能未正常结束，服务状态可能不一致。建议查看异常堆栈并重启服务。",
                    exc_info=True,
                )
        finally:
            stopped = _task_done()
            if stopped:
                self._task = None
                self._stop_evt = None
            else:
                biz.warn(
                    "⚠️ Telegram 轮询停止未完成：任务仍处于运行状态，已保留内部状态以阻止重复启动。建议检查事件循环与 getUpdates 任务泄漏。",
                    exc_info=False,
                )
        if not stopped:
            return
        biz.ok("✅ Telegram 轮询已停止：轮询任务已结束并清理完成。无需操作。")
