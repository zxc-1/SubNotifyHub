"""Telegram Bot API helpers facade."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple, Union

from core.logging import get_biz_logger
from integrations.telegram_client import split_tg_text
from ports.settings_provider import get_settings
from tg_bot.common.outmsg import TgOutMessage

biz = get_biz_logger(__name__)

TextLike = Union[str, TgOutMessage]


@dataclass(slots=True)
class _EditMessageInput:
    chat_id: int
    message_id: int
    text: str
    reply_markup: Optional[Dict[str, Any]]


def _resolve_token(token: Optional[str] = None) -> str:
    if token is not None:
        return str(token or "").strip()
    settings = get_settings()
    return str(getattr(settings, "TG_BOT_TOKEN", "") or "").strip()


def _coerce_text_and_markup(
    text: TextLike,
    reply_markup: Optional[Dict[str, Any]] = None,
) -> Tuple[str, Optional[Dict[str, Any]]]:
    if isinstance(text, TgOutMessage):
        coerced_text = str(text.text or "")
        coerced_markup = reply_markup if reply_markup is not None else text.reply_markup
        return coerced_text, coerced_markup
    if isinstance(text, str):
        return text, reply_markup

    biz.fail(
        "❌ 发送 Telegram 消息失败：消息内容类型错误，已返回错误提示给用户。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。",
        stage="tg_send",
        text_type=type(text).__name__,
    )
    return "⚠️ 内部错误：消息类型非法", None


def _split_tg_text(msg: str) -> list[str]:
    return split_tg_text(str(msg or ""))


def _needs_html_parse_mode(text: str) -> bool:
    value = str(text or "")
    return ('<a href="' in value) and ("</a>" in value)


def _tg_audit_max_len() -> int:
    from .telegram_audit_ops import tg_audit_max_len

    return tg_audit_max_len()


def _tg_audit_trim(text: str, max_len: int) -> str:
    from .telegram_audit_ops import tg_audit_trim

    return tg_audit_trim(text, max_len)


def _tg_audit_hash(text: str) -> str:
    from .telegram_audit_ops import tg_audit_hash

    return tg_audit_hash(text)


def _warn_ignored_html_parse_mode() -> None:
    from .telegram_audit_ops import warn_ignored_html_parse_mode

    warn_ignored_html_parse_mode()


def _warn_ignored_caption_edit_audit() -> None:
    from .telegram_audit_ops import warn_ignored_caption_edit_audit

    warn_ignored_caption_edit_audit()


def _throttled_tg_updates_err(msg: str, *, interval_sec: float = 30.0) -> None:
    from .telegram_audit_ops import throttled_tg_updates_err

    throttled_tg_updates_err(msg, interval_sec=interval_sec)


async def _tg_call(method: str, payload: Dict[str, Any], *, token: Optional[str] = None) -> None:
    from .telegram_retry_ops import tg_call

    await tg_call(method, payload, token=token)


async def _tg_call_json(
    method: str,
    *,
    token: Optional[str] = None,
    json_payload: Dict[str, Any] | None = None,
    data: Dict[str, Any] | None = None,
    files: Dict[str, Any] | None = None,
    timeout: float = 20.0,
    max_attempts: int = 3,
    backoff: Tuple[float, float] = (0.0, 1.0),
    log_ctx: str = "",
) -> Optional[Dict[str, Any]]:
    from .telegram_retry_ops import tg_call_json

    return await tg_call_json(
        method,
        token=token,
        json_payload=json_payload,
        data=data,
        files=files,
        timeout=timeout,
        max_attempts=max_attempts,
        backoff=backoff,
        log_ctx=log_ctx,
    )


async def _tg_call_json_ordered(
    chat_id: int,
    method: str,
    *,
    token: Optional[str] = None,
    json_payload: Dict[str, Any] | None = None,
    data: Dict[str, Any] | None = None,
    files: Dict[str, Any] | None = None,
    timeout: float = 20.0,
    max_attempts: int = 3,
    backoff: Tuple[float, float] = (0.0, 1.0),
    log_ctx: str = "",
    retry_429: int = 3,
) -> Optional[Dict[str, Any]]:
    from .telegram_retry_ops import tg_call_json_ordered

    return await tg_call_json_ordered(
        chat_id,
        method,
        token=token,
        json_payload=json_payload,
        data=data,
        files=files,
        timeout=timeout,
        max_attempts=max_attempts,
        backoff=backoff,
        log_ctx=log_ctx,
        retry_429=retry_429,
    )


async def tg_call_json(
    method: str,
    *,
    token: Optional[str] = None,
    json_payload: Dict[str, Any] | None = None,
    data: Dict[str, Any] | None = None,
    files: Dict[str, Any] | None = None,
    timeout: float = 20.0,
    max_attempts: int = 3,
    backoff: Tuple[float, float] = (0.0, 1.0),
    log_ctx: str = "",
) -> Optional[Dict[str, Any]]:
    from .telegram_retry_ops import tg_call_json_public

    return await tg_call_json_public(
        method,
        token=token,
        json_payload=json_payload,
        data=data,
        files=files,
        timeout=timeout,
        max_attempts=max_attempts,
        backoff=backoff,
        log_ctx=log_ctx,
    )


async def tg_send_message_with_token(
    chat_id: int,
    text: TextLike,
    *,
    token: str,
    reply_markup: Optional[Dict[str, Any]] = None,
) -> Optional[int]:
    from .telegram_send_ops import tg_send_message_with_token as _tg_send_message_with_token

    if reply_markup is None:
        return await _tg_send_message_with_token(chat_id, text, token=token)
    return await _tg_send_message_with_token(chat_id, text, token=token, reply_markup=reply_markup)


async def tg_get_updates(
    token: str,
    *,
    offset: int,
    timeout: int,
    limit: int = 50,
    allowed_updates: Optional[list[str]] = None,
) -> list[Dict[str, Any]]:
    from .telegram_retry_ops import tg_get_updates as _tg_get_updates

    return await _tg_get_updates(token, offset=offset, timeout=timeout, limit=limit, allowed_updates=allowed_updates)


async def tg_send_message_ret(
    chat_id: int,
    text: TextLike,
    reply_markup: Optional[Dict[str, Any]] = None,
) -> Optional[int]:
    from .telegram_send_ops import tg_send_message_ret as _tg_send_message_ret

    if reply_markup is None:
        return await _tg_send_message_ret(chat_id, text)
    return await _tg_send_message_ret(chat_id, text, reply_markup=reply_markup)


async def tg_send_photo_ret(
    chat_id: int,
    png_bytes: bytes,
    caption: str = "",
    reply_markup: Optional[Dict[str, Any]] = None,
) -> Optional[int]:
    from .telegram_media_ops import tg_send_photo_ret as _tg_send_photo_ret

    if reply_markup is None:
        return await _tg_send_photo_ret(chat_id, png_bytes, caption=caption)
    return await _tg_send_photo_ret(chat_id, png_bytes, caption=caption, reply_markup=reply_markup)


async def tg_send_message(
    chat_id: int,
    text: TextLike,
    reply_markup: Optional[Dict[str, Any]] = None,
) -> None:
    from .telegram_send_ops import tg_send_message as _tg_send_message

    if reply_markup is None:
        return await _tg_send_message(chat_id, text)
    return await _tg_send_message(chat_id, text, reply_markup=reply_markup)


async def tg_answer_callback(callback_query_id: str, text: TextLike, show_alert: bool = False) -> None:
    from .telegram_send_ops import tg_answer_callback as _tg_answer_callback

    if show_alert:
        return await _tg_answer_callback(callback_query_id, text, show_alert=True)
    return await _tg_answer_callback(callback_query_id, text)


def normalize_edit_input(
    chat_id: int,
    message_id: int,
    text: TextLike,
    reply_markup: Optional[Dict[str, Any]] = None,
) -> _EditMessageInput:
    from .telegram_edit_ops import normalize_edit_input as _normalize_edit_input

    return _normalize_edit_input(chat_id, message_id, text, reply_markup)


def _log_edit_audit(request: _EditMessageInput, *, with_keyboard: bool) -> None:
    from .telegram_audit_ops import log_edit_audit

    log_edit_audit(request, with_keyboard=with_keyboard)


def _edit_text_payload(request: _EditMessageInput) -> Dict[str, Any]:
    from .telegram_edit_ops import edit_text_payload

    return edit_text_payload(request)


def _edit_caption_payload(request: _EditMessageInput) -> Dict[str, Any]:
    from .telegram_edit_ops import edit_caption_payload

    return edit_caption_payload(request)


def _edit_completed(response: Optional[Dict[str, Any]]) -> bool:
    from .telegram_edit_ops import edit_completed

    return edit_completed(response)


async def try_primary_edit(request: _EditMessageInput) -> Optional[Dict[str, Any]]:
    from .telegram_edit_ops import try_primary_edit as _try_primary_edit

    return await _try_primary_edit(request)


async def try_markup_edit(request: _EditMessageInput, *, detail_message: str) -> bool:
    from .telegram_edit_ops import try_markup_edit as _try_markup_edit

    return await _try_markup_edit(request, detail_message=detail_message)


async def fallback_send_new_message(request: _EditMessageInput) -> None:
    from .telegram_edit_ops import fallback_send_new_message as _fallback_send_new_message

    return await _fallback_send_new_message(request)


async def tg_edit_message(chat_id: int, message_id: int, text: TextLike) -> None:
    from .telegram_edit_ops import tg_edit_message as _tg_edit_message

    return await _tg_edit_message(chat_id, message_id, text)


async def tg_edit_message_kb(
    chat_id: int,
    message_id: int,
    text: TextLike,
    reply_markup: Optional[Dict[str, Any]] = None,
) -> None:
    from .telegram_edit_ops import tg_edit_message_kb as _tg_edit_message_kb

    if reply_markup is None:
        return await _tg_edit_message_kb(chat_id, message_id, text)
    return await _tg_edit_message_kb(chat_id, message_id, text, reply_markup=reply_markup)


async def tg_edit_message_caption_kb(
    chat_id: int,
    message_id: int,
    text: TextLike,
    reply_markup: Optional[Dict[str, Any]] = None,
) -> None:
    from .telegram_edit_ops import tg_edit_message_caption_kb as _tg_edit_message_caption_kb

    if reply_markup is None:
        return await _tg_edit_message_caption_kb(chat_id, message_id, text)
    return await _tg_edit_message_caption_kb(chat_id, message_id, text, reply_markup=reply_markup)


async def tg_edit_message_caption_clear_kb(chat_id: int, message_id: int, text: TextLike) -> None:
    from .telegram_edit_ops import tg_edit_message_caption_clear_kb as _tg_edit_message_caption_clear_kb

    return await _tg_edit_message_caption_clear_kb(chat_id, message_id, text)


async def tg_edit_message_clear_kb(chat_id: int, message_id: int, text: TextLike) -> None:
    from .telegram_edit_ops import tg_edit_message_clear_kb as _tg_edit_message_clear_kb

    return await _tg_edit_message_clear_kb(chat_id, message_id, text)


async def tg_clear_keyboard(chat_id: int, message_id: int) -> None:
    from .telegram_edit_ops import tg_clear_keyboard as _tg_clear_keyboard

    return await _tg_clear_keyboard(chat_id, message_id)


async def tg_delete_message(chat_id: int, message_id: int) -> None:
    from .telegram_edit_ops import tg_delete_message as _tg_delete_message

    return await _tg_delete_message(chat_id, message_id)
