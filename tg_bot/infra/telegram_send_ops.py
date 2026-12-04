from __future__ import annotations

import inspect
from importlib import import_module
from typing import TYPE_CHECKING, Any, Dict, Optional

from core.logging import get_biz_logger
from tg_bot.infra.telegram_retry_ops import tg_api_retry_options


class _TelegramApiProxy:
    def __getattr__(self, name: str):
        return getattr(import_module("tg_bot.infra.telegram_api"), name)


core_api = _TelegramApiProxy()

biz = get_biz_logger(__name__)

if TYPE_CHECKING:
    from tg_bot.infra.telegram_api import TextLike as TelegramTextLike
else:
    TelegramTextLike = Any


def _send_message_response_ok(response: Any) -> bool:
    if not isinstance(response, dict):
        return False
    return response.get("ok") is not False


def _call_supports_kwargs(fn: Any, option_keys: set[str]) -> bool:
    try:
        signature = inspect.signature(fn)
    except (TypeError, ValueError):
        return True
    parameters = signature.parameters.values()
    if any(param.kind is inspect.Parameter.VAR_KEYWORD for param in parameters):
        return True
    names = set(signature.parameters)
    return option_keys.issubset(names)


async def _call_send_message(chat_id: int, payload: Dict[str, Any], *, token: str | None = None) -> Any:
    retry_options = tg_api_retry_options(log_ctx="tg:sendMessage")
    kwargs: Dict[str, Any] = {"json_payload": payload}
    if token is not None:
        kwargs["token"] = token
    if _call_supports_kwargs(core_api._tg_call_json_ordered, set(retry_options)):
        kwargs.update(retry_options)
    return await core_api._tg_call_json_ordered(int(chat_id), "sendMessage", **kwargs)


async def tg_send_message_with_token(
    chat_id: int,
    text: TelegramTextLike,
    *,
    token: str,
    reply_markup: Optional[Dict[str, Any]] = None,
) -> Optional[int]:
    if not chat_id:
        return None

    text2, rm2 = core_api._coerce_text_and_markup(text, reply_markup)
    chunks = core_api._split_tg_text(text2)
    if not chunks:
        return None

    first_mid: Optional[int] = None
    for index, chunk in enumerate(chunks):
        payload: Dict[str, Any] = {
            "chat_id": int(chat_id),
            "text": chunk,
            "disable_web_page_preview": True,
        }
        if index == 0 and rm2 is not None:
            payload["reply_markup"] = rm2
        response = await _call_send_message(int(chat_id), payload, token=token)
        if not _send_message_response_ok(response):
            return None
        if index != 0:
            continue
        try:
            first_mid = int((response or {}).get("result", {}).get("message_id") or 0) or None
        except (AttributeError, TypeError, ValueError) as exc:
            biz.detail(
                "ℹ️ 解析消息 ID 失败：无法从 Telegram 响应中提取 message_id。可能原因：响应格式异常或发送失败。影响：无法追踪此消息，后续编辑/删除操作可能失败",
                错误=str(exc),
            )
            first_mid = None
        if first_mid is None:
            return None
    return first_mid


async def tg_send_message_ret(
    chat_id: int,
    text: TelegramTextLike,
    reply_markup: Optional[Dict[str, Any]] = None,
) -> Optional[int]:
    if not chat_id:
        return None

    text2, rm2 = core_api._coerce_text_and_markup(text, reply_markup)
    chunks = core_api._split_tg_text(text2)
    if not chunks:
        return None

    first_mid: Optional[int] = None
    core_api._tg_audit_max_len()
    for index, chunk in enumerate(chunks):
        payload: Dict[str, Any] = {
            "chat_id": int(chat_id),
            "text": chunk,
            "disable_web_page_preview": True,
        }
        if core_api._needs_html_parse_mode(chunk):
            payload["parse_mode"] = "HTML"
        if index == 0 and rm2 is not None:
            payload["reply_markup"] = rm2

        try:
            biz.ok(
                "📤 TG 发送消息",
                stage="tg_audit",
                chat_id=int(chat_id),
                chunk_index=index,
                text_len=len(str(chunk or "")),
                text_hash=core_api._tg_audit_hash(str(chunk or "")),
                has_keyboard=bool(index == 0 and rm2 is not None),
            )
        except Exception:
            core_api._warn_ignored_html_parse_mode()

        response = await _call_send_message(int(chat_id), payload)
        if not _send_message_response_ok(response):
            return None
        if index != 0:
            continue

        try:
            first_mid = int((response or {}).get("result", {}).get("message_id") or 0) or None
            try:
                biz.ok("✅ TG 发送消息成功", stage="tg_audit", chat_id=int(chat_id), message_id=first_mid)
            except Exception:
                core_api._warn_ignored_html_parse_mode()
        except (AttributeError, TypeError, ValueError) as exc:
            biz.detail(
                "ℹ️ 解析发送消息响应失败：无法从 Telegram 响应中提取 message_id。"
                "可能原因：响应格式异常或消息发送失败。影响：无法追踪此消息，后续编辑/删除操作可能失败",
                错误=str(exc),
            )
            first_mid = None
        if first_mid is None:
            return None
    return first_mid


async def tg_send_message(
    chat_id: int,
    text: TelegramTextLike,
    reply_markup: Optional[Dict[str, Any]] = None,
) -> None:
    await tg_send_message_ret(chat_id, text, reply_markup=reply_markup)


async def tg_answer_callback(callback_query_id: str, text: TelegramTextLike, show_alert: bool = False) -> None:
    payload = {
        "callback_query_id": callback_query_id,
        "text": core_api._coerce_text_and_markup(text, None)[0],
        "show_alert": bool(show_alert),
    }
    core_api._tg_audit_max_len()
    try:
        biz.ok(
            "📤 TG 回复回调",
            stage="tg_audit",
            callback_id=str(callback_query_id or "")[:32] or None,
            text_len=len(str(payload.get("text") or "")),
            text_hash=core_api._tg_audit_hash(str(payload.get("text") or "")),
        )
    except Exception:
        core_api._warn_ignored_html_parse_mode()
    await core_api._tg_call("answerCallbackQuery", payload)
