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
    async def send_photo_ret(self, chat_id: int, png_bytes: bytes, caption: str = "", reply_markup: Optional[Dict[str, Any]] = None) -> Optional[int]: ...
    async def answer_callback(self, callback_query_id: str, text: Any) -> None: ...
    async def edit_message(self, chat_id: int, message_id: int, text: Any) -> None: ...
    async def edit_message_kb(self, chat_id: int, message_id: int, text: Any, reply_markup: Optional[Dict[str, Any]] = None) -> None: ...
    async def edit_message_clear_kb(self, chat_id: int, message_id: int, text: Any) -> None: ...
    async def clear_keyboard(self, chat_id: int, message_id: int) -> None: ...
    async def delete_message(self, chat_id: int, message_id: int) -> None: ...

    async def get_updates(self, *, offset: int | None = None, timeout: int | None = None, allowed_updates: list[str] | None = None) -> list[dict[str, Any]]: ...


_API: TgBotApiPort | None = None


def set_tg_bot_api(api: TgBotApiPort | None) -> None:
    global _API
    _API = api


class _DefaultLegacyAdapter:
    """Default adapter that delegates to the legacy implementation.

    Import is lazy to avoid hard reverse-dependencies at module import time.
    """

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
        from tg_bot.infra.telegram_api import tg_call_json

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
        from tg_bot.infra.telegram_api import tg_send_message

        await tg_send_message(int(chat_id), text, reply_markup=reply_markup)

    async def send_message_with_token(
        self,
        chat_id: int,
        text: Any,
        *,
        token: str | None,
        reply_markup: Optional[Dict[str, Any]] = None,
    ) -> None:
        from tg_bot.infra.telegram_api import tg_send_message_with_token

        await tg_send_message_with_token(int(chat_id), text, reply_markup=reply_markup, token=token)

    async def send_message_ret(self, chat_id: int, text: Any, reply_markup: Optional[Dict[str, Any]] = None) -> Optional[int]:
        from tg_bot.infra.telegram_api import tg_send_message_ret

        return await tg_send_message_ret(int(chat_id), text, reply_markup=reply_markup)

    async def send_photo_ret(self, chat_id: int, png_bytes: bytes, caption: str = "", reply_markup: Optional[Dict[str, Any]] = None) -> Optional[int]:
        from tg_bot.infra.telegram_api import tg_send_photo_ret

        return await tg_send_photo_ret(int(chat_id), png_bytes, caption=caption, reply_markup=reply_markup)

    async def answer_callback(self, callback_query_id: str, text: Any) -> None:
        from tg_bot.infra.telegram_api import tg_answer_callback

        await tg_answer_callback(str(callback_query_id), text)

    async def edit_message(self, chat_id: int, message_id: int, text: Any) -> None:
        from tg_bot.infra.telegram_api import tg_edit_message

        await tg_edit_message(int(chat_id), int(message_id), text)

    async def edit_message_kb(
        self,
        chat_id: int,
        message_id: int,
        text: Any,
        reply_markup: Optional[Dict[str, Any]] = None,
    ) -> None:
        from tg_bot.infra.telegram_api import tg_edit_message_kb

        await tg_edit_message_kb(int(chat_id), int(message_id), text, reply_markup=reply_markup)

    async def edit_message_clear_kb(self, chat_id: int, message_id: int, text: Any) -> None:
        from tg_bot.infra.telegram_api import tg_edit_message_clear_kb

        await tg_edit_message_clear_kb(int(chat_id), int(message_id), text)

    async def clear_keyboard(self, chat_id: int, message_id: int) -> None:
        from tg_bot.infra.telegram_api import tg_clear_keyboard

        await tg_clear_keyboard(int(chat_id), int(message_id))

    async def delete_message(self, chat_id: int, message_id: int) -> None:
        from tg_bot.infra.telegram_api import tg_delete_message

        await tg_delete_message(int(chat_id), int(message_id))

    async def get_updates(
        self,
        *,
        offset: int | None = None,
        timeout: int | None = None,
        allowed_updates: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        from tg_bot.infra.telegram_api import tg_get_updates

        return await tg_get_updates(offset=offset, timeout=timeout, allowed_updates=allowed_updates)


def get_tg_bot_api() -> TgBotApiPort:
    global _API
    if _API is None:
        _API = _DefaultLegacyAdapter()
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


async def tg_send_photo_ret(chat_id: int, png_bytes: bytes, caption: str = "", reply_markup: Optional[Dict[str, Any]] = None) -> Optional[int]:
    return await get_tg_bot_api().send_photo_ret(chat_id, png_bytes, caption=caption, reply_markup=reply_markup)


async def tg_answer_callback(callback_query_id: str, text: Any) -> None:
    await get_tg_bot_api().answer_callback(callback_query_id, text)


async def tg_edit_message(chat_id: int, message_id: int, text: Any) -> None:
    await get_tg_bot_api().edit_message(chat_id, message_id, text)


async def tg_edit_message_kb(
    chat_id: int,
    message_id: int,
    text: Any,
    reply_markup: Optional[Dict[str, Any]] = None,
) -> None:
    await get_tg_bot_api().edit_message_kb(chat_id, message_id, text, reply_markup=reply_markup)


async def tg_edit_message_clear_kb(chat_id: int, message_id: int, text: Any) -> None:
    await get_tg_bot_api().edit_message_clear_kb(chat_id, message_id, text)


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
