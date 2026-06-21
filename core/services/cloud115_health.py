from __future__ import annotations

import asyncio
import importlib

from core.env_utils import _FALSY_VALUES, _TRUTHY_VALUES
from core.logging import get_biz_logger_adapter
from core.task_registry import TaskRegistry
from ports.telegram import TelegramCaller
from settings.runtime import get_settings

logger = get_biz_logger_adapter(__name__)


def _settings_bool(value: object, *, default: bool = True) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    raw = str(value).strip().lower()
    if raw in _TRUTHY_VALUES:
        return True
    if raw in _FALSY_VALUES:
        return False
    return bool(value)


class Cloud115HealthService:
    name = "cloud115_cookie_health"

    def __init__(self, *, app, registry: TaskRegistry, tg: TelegramCaller | None = None) -> None:
        self._app = app
        self._reg = registry
        self._tg = tg
        self._stop_evt: asyncio.Event | None = None
        self._task: asyncio.Task | None = None

    def _add_warning(self, key: str) -> None:
        try:
            ws = getattr(self._app.state, "health_warnings", None)
            if ws is None:
                return
            if key not in ws:
                ws.append(key)
        except Exception as e:
            logger.warn_once("115 健康检查：add_warning 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)

    def _remove_warning(self, key: str) -> None:
        try:
            ws = getattr(self._app.state, "health_warnings", None)
            if ws is None:
                return
            while key in ws:
                ws.remove(key)
        except Exception as e:
            logger.warn_once("115 健康检查：remove_warning 失败。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", exc=e)

    async def start(self) -> None:
        s = get_settings()
        if not _settings_bool(getattr(s, "CLOUD115_HEALTHCHECK_ENABLED", True), default=True):
            return

        # Optional integration: keep the dependency behind a dynamic import so
        # core stays infrastructure-only.
        try:
            mod = importlib.import_module("integrations.cloud115.health")
            Cloud115HealthState = mod.Cloud115HealthState
            run_cloud115_cookie_health_loop = mod.run_cloud115_cookie_health_loop
        except (ImportError, AttributeError) as e:
            logger.warn_once(
                f"⚠️ 非关键异常已忽略：115 云盘健康检查模块加载失败（已忽略） - 原因={type(e).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            )
            return

        stop_evt = asyncio.Event()
        self._stop_evt = stop_evt

        # Expose state on app.state for admin UI.
        try:
            self._app.state.cloud115_health_stop = stop_evt
            self._app.state.cloud115_health_state = Cloud115HealthState()
        except (AttributeError, TypeError) as e:
            logger.warn_once(
                f"⚠️ 非关键异常已忽略：115 云盘健康检查状态初始化失败（已忽略） - 原因={type(e).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            )

        async def _notify(text: str) -> None:
            """Best-effort notification hook."""
            tg = self._tg
            if tg is None:
                return

            try:
                s = get_settings()
                ids = list(getattr(s, "TG_BOT_ALLOWED_USER_IDS", []) or [])
            except (AttributeError, TypeError, ValueError) as e:
                logger.warn_once(
                    f"⚠️ 非关键异常已忽略：Telegram 用户 ID 列表读取失败（已忽略） - 原因={type(e).__name__}。"
                    "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                )
                ids = []

            if not ids:
                return

            payload_base = {"text": str(text or ""), "disable_web_page_preview": True}
            for uid in ids:
                try:
                    payload = dict(payload_base)
                    payload["chat_id"] = int(uid)
                    await tg.call_json("sendMessage", params=payload)
                except Exception as e:
                    logger.warn_once(
                        "115 健康检查：notify 失败 uid=%s。建议：如需排查请查看 traceback；必要时可设置 BIZ_DETAIL=1 输出更多调试细节。", uid, exc=e
                    )

        self._task = await self._reg.create_task(
            run_cloud115_cookie_health_loop(
                stop_evt=stop_evt,
                state=getattr(self._app.state, "cloud115_health_state", Cloud115HealthState()),
                add_warning=self._add_warning,
                remove_warning=self._remove_warning,
                notify=_notify,
            ),
            name=self.name,
        )

    async def stop(self) -> None:
        try:
            if self._stop_evt is not None:
                self._stop_evt.set()
        except (AttributeError, RuntimeError) as e:
            logger.warn_once(
                f"⚠️ 非关键异常已忽略：115 云盘健康检查停止事件设置失败（已忽略） - 原因={type(e).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            )

        t = self._task
        if not t:
            return
        try:
            await asyncio.wait_for(t, timeout=20.0)
        except asyncio.TimeoutError:
            try:
                t.cancel()
            except (RuntimeError, AttributeError) as e:
                logger.warn_once(
                    f"⚠️ 非关键异常已忽略：115 云盘健康检查任务取消失败（已忽略） - 原因={type(e).__name__}。"
                    "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                )
        except (asyncio.CancelledError, RuntimeError) as e:
            logger.warn_once(
                f"⚠️ 非关键异常已忽略：115 云盘健康检查任务等待失败（已忽略） - 原因={type(e).__name__}。"
                "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            )
