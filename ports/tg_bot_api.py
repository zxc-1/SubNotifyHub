"""Telegram Bot API port used by tg_bot features.

Goal: make tg_bot业务层依赖 ports，而不是直接 import tg_bot.infra.telegram_api。

We keep the function-style helpers (tg_send_message...) for minimal call-site
changes, but they now delegate to a bound port implementation.
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Protocol, runtime_checkable

# Backward-compatible alias (legacy tg_bot.telegram_api re-export)
TextLike = Any


@runtime_checkable
class TgBotApiPort(Protocol):
    async def call_json(
        self,
        method: str,
        *,
        json_payload: Dict[str, Any] | None = None,
        data: Dict[str, Any] | None = None,
        files: Dict[str, Any] | None = None,
        token: str | None = None,
        timeout: float | None = None,
    ) -> Optional[Dict[str, Any]]: ...

    async def send_message(self, chat_id: int, text: Any, reply_markup: Optional[Dict[str, Any]] = None) -> None: ...
    async def send_message_with_token(
        self,
        chat_id: int,
        text: Any,
        *,
        token: str | None,
        reply_markup: Optional[Dict[str, Any]] = None,
    ) -> None: ...
    async def send_message_ret(self, chat_id: int, text: Any, reply_markup: Optional[Dict[str, Any]] = None) -> Optional[int]: ...
    async def send_message_once(self, chat_id: int, text: Any, *, token: str, reply_markup: Optional[Dict[str, Any]] = None) -> Optional[int]: ...
    async def send_photo_ret(self, chat_id: int, png_bytes: bytes, caption: str = "", reply_markup: Optional[Dict[str, Any]] = None) -> Optional[int]: ...
    async def answer_callback(self, callback_query_id: str, text: Any, show_alert: bool = False) -> None: ...
    async def edit_message(self, chat_id: int, message_id: int, text: Any) -> Optional[bool]: ...
    async def edit_message_kb(self, chat_id: int, message_id: int, text: Any, reply_markup: Optional[Dict[str, Any]] = None) -> Optional[bool]: ...
    async def edit_message_caption_kb(self, chat_id: int, message_id: int, text: Any, reply_markup: Optional[Dict[str, Any]] = None) -> Optional[bool]: ...
    async def edit_message_clear_kb(self, chat_id: int, message_id: int, text: Any) -> Optional[bool]: ...
    async def edit_message_caption_clear_kb(self, chat_id: int, message_id: int, text: Any) -> Optional[bool]: ...
    async def clear_keyboard(self, chat_id: int, message_id: int) -> None: ...
    async def delete_message(self, chat_id: int, message_id: int) -> None: ...

    async def get_updates(self, *, offset: int | None = None, timeout: int | None = None, allowed_updates: list[str] | None = None) -> list[dict[str, Any]]: ...


_API: TgBotApiPort | None = None


def set_tg_bot_api(api: TgBotApiPort | None) -> None:
    global _API
    _API = api


def clear_tg_bot_api(expected: TgBotApiPort | None = None) -> bool:
    global _API
    if expected is not None and _API is not expected:
        return False
    _API = None
    return True


def get_tg_bot_api() -> TgBotApiPort:
    global _API
    if _API is None:
        # Fail-fast: Port 层必须保持纯净，不允许在此处偷懒加载实现层。
        # 依赖注入应在启动期完成（bootstrap/bootstrap_lifespan.py）。
        raise RuntimeError(
            "Telegram Bot API 未注入：系统尚未绑定 TgBotApiPort 实现。"
            "可能原因：启动流程未执行注入，或引导代码被裁剪。"
            "影响：TG 机器人入站/菜单/回调等功能将不可用。"
            "建议：在启动阶段实例化 tg_bot.infra.telegram_api_adapter.TelegramBotApiAdapter 并调用 set_tg_bot_api(...)。"
        )
    return _API


# ---------------------------------------------------------------------------
# Convenience wrappers (drop-in replacements for legacy imports)
# ---------------------------------------------------------------------------


async def tg_call_json(
    method: str,
    *,
    token: str | None = None,
    json_payload: Dict[str, Any] | None = None,
    data: Dict[str, Any] | None = None,
    files: Dict[str, Any] | None = None,
    timeout: float | None = None,
) -> Optional[Dict[str, Any]]:
    return await get_tg_bot_api().call_json(
        method,
        token=token,
        json_payload=json_payload,
        data=data,
        files=files,
        timeout=timeout,
    )


async def tg_send_message(chat_id: int, text: Any, reply_markup: Optional[Dict[str, Any]] = None) -> None:
    await get_tg_bot_api().send_message(chat_id, text, reply_markup=reply_markup)


async def tg_send_message_with_token(
    chat_id: int,
    text: Any,
    *,
    token: str | None,
    reply_markup: Optional[Dict[str, Any]] = None,
) -> None:
    await get_tg_bot_api().send_message_with_token(chat_id, text, token=token, reply_markup=reply_markup)


async def tg_send_message_ret(chat_id: int, text: Any, reply_markup: Optional[Dict[str, Any]] = None) -> Optional[int]:
    return await get_tg_bot_api().send_message_ret(chat_id, text, reply_markup=reply_markup)


async def tg_send_message_once(chat_id: int, text: Any, *, token: str, reply_markup: Optional[Dict[str, Any]] = None) -> Optional[int]:
    return await get_tg_bot_api().send_message_once(chat_id, text, token=token, reply_markup=reply_markup)


async def tg_send_photo_ret(chat_id: int, png_bytes: bytes, caption: str = "", reply_markup: Optional[Dict[str, Any]] = None) -> Optional[int]:
    return await get_tg_bot_api().send_photo_ret(chat_id, png_bytes, caption=caption, reply_markup=reply_markup)


async def tg_answer_callback(callback_query_id: str, text: Any, show_alert: bool = False) -> None:
    """应答回调；show_alert=True 时弹窗（要用户点确定），否则是顶部一闪而过的提示。

    第三个参数可以按位置传：SESSION_MANAGER.require_callback 就是按 (qid, text, show_alert) 调用的。
    不弹窗时仍按两个参数调用端口实现。
    """
    api = get_tg_bot_api()
    if show_alert:
        await api.answer_callback(callback_query_id, text, show_alert=True)
        return
    await api.answer_callback(callback_query_id, text)


async def tg_edit_message(chat_id: int, message_id: int, text: Any) -> Optional[bool]:
    return await get_tg_bot_api().edit_message(chat_id, message_id, text)


async def tg_edit_message_kb(
    chat_id: int,
    message_id: int,
    text: Any,
    reply_markup: Optional[Dict[str, Any]] = None,
) -> Optional[bool]:
    return await get_tg_bot_api().edit_message_kb(chat_id, message_id, text, reply_markup=reply_markup)


async def tg_edit_message_caption_kb(
    chat_id: int,
    message_id: int,
    text: Any,
    reply_markup: Optional[Dict[str, Any]] = None,
) -> Optional[bool]:
    return await get_tg_bot_api().edit_message_caption_kb(chat_id, message_id, text, reply_markup=reply_markup)


async def tg_edit_message_clear_kb(chat_id: int, message_id: int, text: Any) -> Optional[bool]:
    return await get_tg_bot_api().edit_message_clear_kb(chat_id, message_id, text)


async def tg_edit_message_caption_clear_kb(chat_id: int, message_id: int, text: Any) -> Optional[bool]:
    return await get_tg_bot_api().edit_message_caption_clear_kb(chat_id, message_id, text)


async def tg_clear_keyboard(chat_id: int, message_id: int) -> None:
    await get_tg_bot_api().clear_keyboard(chat_id, message_id)


async def tg_delete_message(chat_id: int, message_id: int) -> None:
    await get_tg_bot_api().delete_message(chat_id, message_id)


async def tg_get_updates(
    *,
    offset: int | None = None,
    timeout: int | None = None,
    allowed_updates: list[str] | None = None,
) -> list[dict[str, Any]]:
    return await get_tg_bot_api().get_updates(offset=offset, timeout=timeout, allowed_updates=allowed_updates)
