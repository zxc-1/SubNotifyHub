"""最终回执的送达：编辑结果说不准时改发一条新回执，再删掉原来那条。

编辑接口在「请求发出去了但不知道成没成」时返回 None（见 tg_bot/infra/telegram_edit_ops.py），不再自动改发。
进度提示可以这样处理；最终回执不行：原消息可能一直停在「正在提交…」，用户以为没提交又操作一遍。
发送 / 删除接口每次从 ports.tg_bot_api 现取：不少测试只替换了这个模块里的部分名字，模块级导入会让它们导入失败。
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib import import_module
from typing import Any, Awaitable, Callable, Optional

from core.logging import get_biz_logger

biz = get_biz_logger(__name__)

EditThunk = Callable[[], Awaitable[Any]]
SendFn = Callable[..., Awaitable[Any]]
DeleteFn = Callable[[int, int], Awaitable[Any]]


@dataclass(frozen=True)
class _Target:
    chat_id: int
    message_id: int
    text: Any
    reply_markup: Optional[dict]
    scope: str

    def key(self, event: str) -> str:
        return f"{self.scope}:{event}:{self.chat_id}:{self.message_id}"

    def fields(self) -> dict[str, Any]:
        return {"chat_id": self.chat_id, "message_id": self.message_id, "scope": self.scope}


def _port(name: str) -> Any:
    return getattr(import_module("ports.tg_bot_api"), name, None)


def _resend_markup(reply_markup: Any) -> Optional[dict]:
    """只保留真有按钮的键盘：空键盘改发时没有意义，Telegram 也可能拒收。"""
    if isinstance(reply_markup, dict) and reply_markup.get("inline_keyboard"):
        return reply_markup
    return None


async def _try_edit(edit: EditThunk) -> tuple[Any, Optional[BaseException]]:
    try:
        return await edit(), None
    except Exception as exc:  # 编辑抛异常也算「说不准」，交给改发兜底
        return None, exc


async def _try_send(send: Optional[SendFn], target: _Target) -> tuple[Optional[int], Optional[BaseException]]:
    if send is None:
        return None, LookupError("ports.tg_bot_api 里没有 tg_send_message_ret")
    try:
        sent = await send(target.chat_id, target.text, reply_markup=_resend_markup(target.reply_markup))
    except Exception as exc:  # 改发失败要记下原因，由调用方写告警
        return None, exc
    return (int(sent) if sent else None), None


async def _delete_replaced(delete: Optional[DeleteFn], target: _Target, new_message_id: int) -> None:
    if delete is None:
        exc: Optional[BaseException] = LookupError("ports.tg_bot_api 里没有 tg_delete_message")
    else:
        try:
            await delete(target.chat_id, target.message_id)
            return
        except Exception as err:  # 删不掉只会多一条旧消息，记告警即可
            exc = err
    biz.warn_once(
        "⚠️ 改发回执后删除原消息失败：聊天里会多一条旧消息，以新发的那条回执为准；不影响已经执行的操作，不要重复提交。",
        key=target.key("receipt_resent_delete_failed"),
        new_message_id=int(new_message_id),
        exc_info=exc,
        **target.fields(),
    )


async def _send_fresh(target: _Target, send: Optional[SendFn]) -> Optional[int]:
    sent, send_exc = await _try_send(send, target)
    if sent:
        return sent
    biz.warn(
        "⚠️ 回执没有可编辑的原消息，直接发送也失败：操作已经执行，聊天里看不到结果。建议：检查 Telegram 连通性，确认结果后再决定是否重试。",
        exc_info=send_exc,
        **target.fields(),
    )
    return None


async def _resend(target: _Target, send: Optional[SendFn], delete: Optional[DeleteFn], edit: EditThunk, edit_exc: Optional[BaseException]) -> Optional[int]:
    sent, send_exc = await _try_send(send, target)
    if not sent:
        # 改发也没发出去，多半是 Telegram 一时连不上：再编辑一次原消息。编辑是幂等的，第一次其实已经改好时
        # Telegram 回「not modified」也算改好，不会多出一条回执。
        retried, retry_exc = await _try_edit(edit)
        if retried is True:
            biz.warn_once(
                "⚠️ 回执编辑结果不明、改发也失败，再编辑一次原消息成功了：回执在原消息里。无需操作。",
                key=target.key("receipt_resend_retried_edit"),
                exc_info=send_exc or edit_exc,
                **target.fields(),
            )
            return target.message_id
        biz.warn_once(
            "⚠️ 回执编辑结果不明，改发新回执也没发出去：操作已经执行，原消息可能还停在处理中的提示。建议：到对应功能里确认结果，不要重复提交。",
            key=target.key("receipt_resend_failed"),
            exc_info=send_exc or edit_exc or retry_exc,
            **target.fields(),
        )
        return None
    biz.warn_once(
        "⚠️ 回执编辑结果不明：已改发一条新回执，接着删掉原消息（它可能已经改成回执，也可能还停在处理中的提示）。无需操作。",
        key=target.key("receipt_resent"),
        new_message_id=sent,
        exc_info=edit_exc,
        **target.fields(),
    )
    if sent != target.message_id:
        await _delete_replaced(delete, target, sent)
    return sent


async def deliver_receipt(
    *,
    chat_id: int,
    message_id: int,
    text: Any,
    edit: EditThunk,
    scope: str,
    reply_markup: Optional[dict] = None,
    send: Optional[SendFn] = None,
    delete: Optional[DeleteFn] = None,
) -> Optional[int]:
    """把最终回执写进 message_id 那条消息，返回最终承载回执的消息 ID（None 表示聊天里没有可靠的回执）。

    edit 是调用方准备好的编辑动作（不带参数的协程函数），返回编辑接口的原始结果：
    True 已改好；False 被明确拒绝（只有 chat_id 为空时出现），不改发；None 或抛异常都算说不准，
    改发一条新回执并删掉原消息；改发也没发出去时再编辑一次原消息（编辑是幂等的）。
    message_id 为空时没有可编辑的消息，直接发送。
    send / delete 省略时从 ports.tg_bot_api 现取 tg_send_message_ret / tg_delete_message。
    """
    target = _Target(chat_id=int(chat_id or 0), message_id=int(message_id or 0), text=text, reply_markup=reply_markup, scope=str(scope))
    send_fn = send if send is not None else _port("tg_send_message_ret")
    if not target.message_id:
        return await _send_fresh(target, send_fn)
    result, edit_exc = await _try_edit(edit)
    if result is True:
        return target.message_id
    if result is False:
        return None
    delete_fn = delete if delete is not None else _port("tg_delete_message")
    return await _resend(target, send_fn, delete_fn, edit, edit_exc)
