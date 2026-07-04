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


def _tg_api_module() -> ModuleType:
    return import_module("ports.tg_bot_api")


def _callback_guard():
    return import_module("tg_bot.common.callback_guard").CALLBACK_GUARD


async def _ack_account_callback(cbid: str) -> None:
    if not cbid:
        return
    try:
        await _tg_api_module().tg_answer_callback(cbid, "加载中…")
    except Exception:
        _biz().warn_once(
            "⚠️ 账户回调 ACK 失败：已忽略（不影响后续处理）。建议：检查 Telegram API/网络连通性。",
            key=f"acc:ack:{cbid}",
            exc_info=True,
        )


async def _emit_account_failure(chat_id: int, msg_id: int) -> None:
    # M2: reply_markup=None 表示"保留原有按钮不动"（而非清空），让用户失败后仍能就地
    # 点原按钮重试；这与 H8/M3 的"过期即清键盘"是两种语义——那里是死路需清空，这里是
    # 可重试故障需保留入口。故意不传 {"inline_keyboard": []}。
    try:
        await _tg_api_module().tg_edit_message_kb(chat_id, msg_id, "⚠️ 加载失败，请稍后重试", reply_markup=None)
    except Exception:
        _biz().warn_once(
            "⚠️ 发送账户失败提示失败：已忽略（不影响主流程）。建议：检查 Telegram API/网络连通性。",
            key=f"acc:fail_edit:{chat_id}:{msg_id}",
            exc_info=True,
        )


async def _dispatch_account_action(*, act: str, chat_id: int, user_id: int, msg_id: int) -> None:
    if act == "mh":
        await _handlers_module().send_mediahelp_detail(chat_id, user_id, edit_message_id=msg_id)
    elif act == "115":
        await _handlers_module().send_cloud115_detail(chat_id, user_id, edit_message_id=msg_id)
    else:
        await _handlers_module().send_account_panel(chat_id, user_id, edit_message_id=msg_id)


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

    # M2: ACK ASAP so the button stops spinning even while we do sync 115/MediaHelp calls.
    cbid = str(cb.get("id") or "")
    await _ack_account_callback(cbid)

    act = data[len(_acc_cb_prefix()) :]
    _biz().detail(
        "ℹ️ 账户回调处理开始：用户点击了账户面板按钮。说明：正在处理账户相关的回调操作",
        act=act,
    )
    # M2: idempotency guard so rapid clicks don't fan out concurrent 115/MediaHelp calls.
    guard_key = f"acc:{chat_id}:{msg_id}:{act}"
    async with _callback_guard().guard(guard_key, ttl_sec=30.0) as ok:
        if not ok:
            return
        try:
            await _dispatch_account_action(act=act, chat_id=chat_id, user_id=user_id, msg_id=msg_id)
            _biz().ok("✅ 账户回调处理完成：已完成用户请求的账户面板操作并返回结果。无需操作。")
        except (RuntimeError, ValueError, KeyError) as e:
            _biz().warn(
                "⚠️ 账户回调处理失败：无法完成用户请求的操作（原因=%s）。建议检查 MediaHelp/115 连通性后让用户重试。",
                type(e).__name__,
                chat_id=chat_id,
                user_id=user_id,
                reason=type(e).__name__,
            )
            # M2: give the user visible feedback instead of a silently unchanged message.
            await _emit_account_failure(chat_id, msg_id)


def __getattr__(name: str):
    if name == "ACC_CB_PREFIX":
        return _acc_cb_prefix()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
