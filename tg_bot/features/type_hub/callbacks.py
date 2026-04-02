"""Callback handler for TypeHub selection card."""

from __future__ import annotations

from importlib import import_module
from typing import Any, Dict

from core.logging import get_biz_logger
from ports.tg_bot_api import tg_answer_callback

biz = get_biz_logger(__name__)


def _type_hub_cb_prefix() -> str:
    return str(import_module("tg_bot.callbacks.prefixes").CBPrefix.TYPE_HUB)


def _type_hub_usecase_module():
    return import_module("tg_bot.features.type_hub.type_hub_usecase")


def __getattr__(name: str):
    if name == "TYPE_HUB_CB_PREFIX":
        return _type_hub_cb_prefix()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | {"TYPE_HUB_CB_PREFIX"})


async def process_type_hub_callback(cb: Dict[str, Any]) -> None:
    """Entrypoint for callback registry."""
    try:
        await _type_hub_usecase_module().process_type_hub_callback(cb)
    except Exception:
        # Never crash the callback dispatcher.
        try:
            await tg_answer_callback(str(cb.get("id") or ""), "处理失败")
        except Exception:
            biz.warn_once(
                "⚠️ 回调应答失败：无法向 Telegram 返回“处理失败”，但将继续记录错误日志。",
                key="type_hub:answer_callback_failed",
                exc_info=True,
            )
        biz.fail(
            "❌ 类型汇总回调处理失败：处理用户选择时发生未捕获异常。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
            "可能原因：会话已过期、参数解析失败、或下游处理函数异常。"
            "影响：本次选择不会生效，可重新发送链接重试",
            stage="type_hub",
            exc_info=True,
        )
