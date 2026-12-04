"""Ports adapter for Telegram Bot API.

This is the concrete implementation of :class:`ports.tg_bot_api.TgBotApiPort`.

Why this file exists
--------------------
Ports 层必须保持纯净（只定义接口、不依赖实现）。因此实现层的导入与绑定必须
发生在 bootstrap 启动期，而不是 ports 内部进行 lazy import。

This adapter simply delegates to the existing legacy helper functions in
``tg_bot.infra.telegram_api``.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from ports.tg_bot_api import TgBotApiPort
from tg_bot.infra.telegram_api import (
    _resolve_token,
    tg_answer_callback,
    tg_call_json,
    tg_clear_keyboard,
    tg_delete_message,
    tg_edit_message,
    tg_edit_message_caption_clear_kb,
    tg_edit_message_caption_kb,
    tg_edit_message_clear_kb,
    tg_edit_message_kb,
    tg_get_updates,
    tg_send_message,
    tg_send_message_ret,
    tg_send_message_with_token,
    tg_send_photo_ret,
)


class TelegramBotApiAdapter(TgBotApiPort):
    """Default Telegram Bot API adapter used by tg_bot features."""

    async def call_json(
        self,
        method: str,
        *,
        json_payload: Dict[str, Any] | None = None,
        data: Dict[str, Any] | None = None,
        files: Dict[str, Any] | None = None,
        token: str | None = None,
        timeout: float | None = None,
    ) -> Optional[Dict[str, Any]]:
        return await tg_call_json(
            method,
            token=token,
            json_payload=json_payload,
            data=data,
            files=files,
            timeout=float(timeout) if timeout is not None else 20.0,
            log_ctx=f"tg:{method}",
        )

    async def send_message(self, chat_id: int, text: Any, reply_markup: Optional[Dict[str, Any]] = None) -> None:
        await tg_send_message(int(chat_id), text, reply_markup=reply_markup)

    async def send_message_with_token(
        self,
        chat_id: int,
        text: Any,
        *,
        token: str | None,
        reply_markup: Optional[Dict[str, Any]] = None,
    ) -> None:
        # Keep backward compatibility: if token is not provided, fallback to default token.
        if token:
            await tg_send_message_with_token(int(chat_id), text, reply_markup=reply_markup, token=str(token))
            return
        await tg_send_message(int(chat_id), text, reply_markup=reply_markup)

    async def send_message_ret(self, chat_id: int, text: Any, reply_markup: Optional[Dict[str, Any]] = None) -> Optional[int]:
        return await tg_send_message_ret(int(chat_id), text, reply_markup=reply_markup)

    async def send_message_once(self, chat_id: int, text: Any, *, token: str, reply_markup: Optional[Dict[str, Any]] = None) -> Optional[int]:
        from tg_bot.infra.telegram_retry_ops import tg_call_json_ordered

        response = await tg_call_json_ordered(
            int(chat_id),
            "sendMessage",
            token=token,
            json_payload={
                "chat_id": int(chat_id),
                "text": str(text),
                "disable_web_page_preview": True,
                **({"reply_markup": reply_markup} if reply_markup else {}),
            },
            max_attempts=1,
            retry_429=0,
            log_ctx="tg:rapid_receipt",
        )
        if not response or response.get("ok") is not True:
            return None
        result = response.get("result")
        message_id = result.get("message_id") if isinstance(result, dict) else None
        return message_id if type(message_id) is int and message_id > 0 else None

    async def send_photo_ret(
        self,
        chat_id: int,
        png_bytes: bytes,
        caption: str = "",
        reply_markup: Optional[Dict[str, Any]] = None,
    ) -> Optional[int]:
        return await tg_send_photo_ret(int(chat_id), png_bytes, caption=str(caption or ""), reply_markup=reply_markup)

    async def answer_callback(self, callback_query_id: str, text: Any, show_alert: bool = False) -> None:
        if show_alert:
            await tg_answer_callback(str(callback_query_id), text, show_alert=True)
            return
        await tg_answer_callback(str(callback_query_id), text)

    async def edit_message(self, chat_id: int, message_id: int, text: Any) -> Optional[bool]:
        return await tg_edit_message(int(chat_id), int(message_id), text)

    async def edit_message_kb(
        self,
        chat_id: int,
        message_id: int,
        text: Any,
        reply_markup: Optional[Dict[str, Any]] = None,
    ) -> Optional[bool]:
        return await tg_edit_message_kb(int(chat_id), int(message_id), text, reply_markup=reply_markup)

    async def edit_message_caption_kb(
        self,
        chat_id: int,
        message_id: int,
        text: Any,
        reply_markup: Optional[Dict[str, Any]] = None,
    ) -> Optional[bool]:
        return await tg_edit_message_caption_kb(int(chat_id), int(message_id), text, reply_markup=reply_markup)

    async def edit_message_clear_kb(self, chat_id: int, message_id: int, text: Any) -> Optional[bool]:
        return await tg_edit_message_clear_kb(int(chat_id), int(message_id), text)

    async def edit_message_caption_clear_kb(self, chat_id: int, message_id: int, text: Any) -> Optional[bool]:
        return await tg_edit_message_caption_clear_kb(int(chat_id), int(message_id), text)

    async def clear_keyboard(self, chat_id: int, message_id: int) -> None:
        await tg_clear_keyboard(int(chat_id), int(message_id))

    async def delete_message(self, chat_id: int, message_id: int) -> None:
        await tg_delete_message(int(chat_id), int(message_id))

    async def get_updates(
        self,
        *,
        offset: int | None = None,
        timeout: int | None = None,
        allowed_updates: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        return await tg_get_updates(
            _resolve_token(),
            offset=0 if offset is None else offset,
            timeout=25 if timeout is None else timeout,
            allowed_updates=allowed_updates,
        )


__all__ = ["TelegramBotApiAdapter"]
