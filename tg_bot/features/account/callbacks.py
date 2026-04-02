"""Account feature: callback handlers."""

from __future__ import annotations

from importlib import import_module
from types import ModuleType
from typing import TYPE_CHECKING

__all__ = ["ACC_CB_PREFIX", "process_account_callback"]

if TYPE_CHECKING:
    ACC_CB_PREFIX = ""


def _prefixes_module() -> ModuleType:
    return import_module("tg_bot.callbacks.prefixes")


def _handlers_module() -> ModuleType:
    return import_module("tg_bot.features.account.handlers")


def _logging_module() -> ModuleType:
    return import_module("core.logging")


def _biz():
    return _logging_module().get_biz_logger(__name__)


def _acc_cb_prefix() -> str:
    return str(_prefixes_module().CBPrefix.ACC)


async def process_account_callback(cb) -> None:
    data = str(cb.get("data") or "")
    msg = cb.get("message") or {}
    chat = msg.get("chat") or {}
    chat_id = int(chat.get("id") or 0)
    msg_id = int(msg.get("message_id") or 0)

    user = cb.get("from") or {}
    user_id = int(user.get("id") or 0)

    if not chat_id or not msg_id:
        return

    act = data[len(_acc_cb_prefix()) :]
    _biz().detail(
        "ℹ️ 账户回调处理开始：用户点击了账户面板按钮。说明：正在处理账户相关的回调操作",
        act=act,
    )
    try:
        if act in ("refresh", "back", ""):
            await _handlers_module().send_account_panel(chat_id, user_id, edit_message_id=msg_id)
        elif act == "mh":
            await _handlers_module().send_mediahelp_detail(chat_id, user_id, edit_message_id=msg_id)
        elif act == "115":
            await _handlers_module().send_cloud115_detail(chat_id, user_id, edit_message_id=msg_id)
        else:
            await _handlers_module().send_account_panel(chat_id, user_id, edit_message_id=msg_id)
        _biz().ok("✅ 账户回调处理完成：已完成用户请求的账户面板操作并返回结果。无需操作。")
    except (RuntimeError, ValueError, KeyError) as e:
        _biz().warn(
            "⚠️ 账户回调处理失败：无法完成用户请求的操作（原因=%s）。建议检查 MediaHelp/115 连通性后让用户重试。",
            type(e).__name__,
            chat_id=chat_id,
            user_id=user_id,
            reason=type(e).__name__,
        )


def __getattr__(name: str):
    if name == "ACC_CB_PREFIX":
        return _acc_cb_prefix()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
