from __future__ import annotations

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
    from tg_bot.infra.telegram_api import _EditMessageInput as EditMessageInput
else:
    TelegramTextLike = Any
    EditMessageInput = Any


def normalize_edit_input(
    chat_id: int,
    message_id: int,
    text: TelegramTextLike,
    reply_markup: Optional[Dict[str, Any]] = None,
) -> EditMessageInput:
    text2, rm2 = core_api._coerce_text_and_markup(text, reply_markup)
    return core_api._EditMessageInput(
        chat_id=int(chat_id or 0),
        message_id=int(message_id or 0),
        text=str(text2 or ""),
        reply_markup=rm2,
    )


def edit_text_payload(request: EditMessageInput) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "chat_id": request.chat_id,
        "message_id": request.message_id,
        "text": request.text,
        "disable_web_page_preview": True,
    }
    if core_api._needs_html_parse_mode(request.text):
        payload["parse_mode"] = "HTML"
    if request.reply_markup is not None:
        payload["reply_markup"] = request.reply_markup
    return payload


def edit_caption_payload(request: EditMessageInput) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "chat_id": request.chat_id,
        "message_id": request.message_id,
        "caption": request.text,
    }
    if request.reply_markup is not None:
        payload["reply_markup"] = request.reply_markup
    return payload


def edit_completed(response: Optional[Dict[str, Any]]) -> bool:
    if not response:
        return False
    if response.get("ok") is True:
        return True
    return "message is not modified" in str(response.get("description") or "").lower()


# 编辑的结果：改好了 / Telegram 明确拒绝（4xx，消息删了、改不了）/ 说不准（5xx、限流、没有响应，编辑可能已经生效）
_EDIT_DONE = "done"
_EDIT_REJECTED = "rejected"
_EDIT_UNCLEAR = "unclear"


def _tg_status(response: Dict[str, Any]) -> Optional[int]:
    """Telegram 的错误码优先（error_code），没有就用 HTTP 状态码（_status）；都没有返回 None。"""
    for key in ("error_code", "_status"):
        try:
            if response.get(key) is not None:
                return int(response.get(key) or 0)
        except (TypeError, ValueError):
            continue
    return None


def _edit_outcome(response: Optional[Dict[str, Any]]) -> str:
    if edit_completed(response):
        return _EDIT_DONE
    if not response:
        return _EDIT_UNCLEAR
    status = _tg_status(response)
    # 只带 description 的失败结果（没有状态码）按明确拒绝处理，和以前一样接着回退
    if status is None or (400 <= status < 500 and status != 429):
        return _EDIT_REJECTED
    return _EDIT_UNCLEAR


def _warn_edit_unclear(request: EditMessageInput, method: str, response: Optional[Dict[str, Any]]) -> None:
    status = _tg_status(response) if response else None
    reason = "没有响应" if not response else ("限流" if status == 429 else f"状态码 {status or 0}")
    # 用 原因= 而不是 reason=：biz.warn 会把同一 reason 30 秒内的告警节流掉，每次说不准都要单独记
    biz.warn(
        "⚠️ TG 编辑结果不明：Telegram 没有明确返回结果，编辑可能已经生效，为避免重复，没有改发新消息。建议：到聊天里看这条消息有没有更新，没有就再操作一次。",
        stage="tg_api",
        chat_id=int(request.chat_id),
        message_id=int(request.message_id),
        method=method,
        原因=reason,
        描述=str((response or {}).get("description") or "")[:200],
    )


async def try_primary_edit(request: EditMessageInput) -> Optional[Dict[str, Any]]:
    return await core_api._tg_call_json_ordered(
        request.chat_id,
        "editMessageText",
        json_payload=edit_text_payload(request),
        **tg_api_retry_options(log_ctx="tg:editMessageText"),
    )


async def try_markup_edit(request: EditMessageInput, *, detail_message: str) -> bool:
    try:
        response = await core_api._tg_call_json_ordered(
            request.chat_id,
            "editMessageCaption",
            json_payload=edit_caption_payload(request),
            **tg_api_retry_options(log_ctx="tg:editMessageCaption"),
        )
    except Exception:
        biz.detail(detail_message)
        return False
    return edit_completed(response)


async def fallback_send_new_message(request: EditMessageInput) -> bool:
    await core_api.tg_send_message(request.chat_id, request.text, reply_markup=request.reply_markup)
    return True


async def _caption_edit_outcome(request: EditMessageInput) -> str:
    try:
        response = await core_api._tg_call_json_ordered(
            request.chat_id,
            "editMessageCaption",
            json_payload=edit_caption_payload(request),
            **tg_api_retry_options(log_ctx="tg:editMessageCaption"),
        )
    except Exception:
        biz.detail("ℹ️ 编辑消息说明失败：editMessageCaption 调用异常，编辑结果说不准，不改发新消息。")
        return _EDIT_UNCLEAR
    return _edit_outcome(response)


async def _after_text_edit_failed(request: EditMessageInput, response: Optional[Dict[str, Any]]) -> Optional[bool]:
    """改文字没成功：说不准就停；明确拒绝（可能是图片消息）改说明，说明也被明确拒绝才改发新消息。"""
    if _edit_outcome(response) == _EDIT_UNCLEAR:
        _warn_edit_unclear(request, "editMessageText", response)
        return None
    outcome = await _caption_edit_outcome(request)
    if outcome == _EDIT_DONE:
        return True
    if outcome == _EDIT_UNCLEAR:
        _warn_edit_unclear(request, "editMessageCaption", None)
        return None
    return await fallback_send_new_message(request)


async def tg_edit_message(chat_id: int, message_id: int, text: TelegramTextLike) -> Optional[bool]:
    if not chat_id:
        return False
    request = normalize_edit_input(chat_id, message_id, text)
    if not request.message_id:
        return await fallback_send_new_message(request)

    core_api._log_edit_audit(request, with_keyboard=False)
    if request.reply_markup is not None:
        return await tg_edit_message_kb(chat_id, message_id, request.text, reply_markup=request.reply_markup)

    response = await try_primary_edit(request)
    if edit_completed(response):
        return True
    return await _after_text_edit_failed(request, response)


async def tg_edit_message_kb(
    chat_id: int,
    message_id: int,
    text: TelegramTextLike,
    reply_markup: Optional[Dict[str, Any]] = None,
) -> Optional[bool]:
    if not chat_id:
        return False
    request = normalize_edit_input(chat_id, message_id, text, reply_markup)
    if not request.message_id:
        return await fallback_send_new_message(request)

    core_api._log_edit_audit(request, with_keyboard=True)
    response = await try_primary_edit(request)
    if edit_completed(response):
        return True
    return await _after_text_edit_failed(request, response)


async def tg_edit_message_caption_kb(
    chat_id: int,
    message_id: int,
    text: TelegramTextLike,
    reply_markup: Optional[Dict[str, Any]] = None,
) -> Optional[bool]:
    if not chat_id:
        return False
    if not message_id:
        await core_api.tg_send_message(chat_id, text, reply_markup=reply_markup)
        return True

    text2, rm2 = core_api._coerce_text_and_markup(text, reply_markup)
    core_api._tg_audit_max_len()
    try:
        biz.ok(
            "📤 TG 编辑标题(带键盘)",
            stage="tg_audit",
            chat_id=int(chat_id),
            message_id=int(message_id),
            caption_len=len(str(text2 or "")),
            caption_hash=core_api._tg_audit_hash(str(text2 or "")),
            has_keyboard=bool(rm2 is not None),
        )
    except Exception:
        core_api._warn_ignored_caption_edit_audit()

    payload = {
        "chat_id": int(chat_id),
        "message_id": int(message_id),
        "caption": str(text2 or ""),
    }
    if core_api._needs_html_parse_mode(str(text2 or "")):
        payload["parse_mode"] = "HTML"
    if rm2 is not None:
        payload["reply_markup"] = rm2

    response = await core_api._tg_call_json_ordered(
        int(chat_id),
        "editMessageCaption",
        json_payload=payload,
        **tg_api_retry_options(log_ctx="tg:editMessageCaption"),
    )
    outcome = _edit_outcome(response)
    if outcome == _EDIT_DONE:
        return True
    if outcome == _EDIT_REJECTED and _has_no_caption(response):
        # 不是图片消息：改文字
        return await tg_edit_message_kb(chat_id, message_id, text2, reply_markup=rm2)
    request = normalize_edit_input(chat_id, message_id, text2, rm2)
    if outcome == _EDIT_UNCLEAR:
        _warn_edit_unclear(request, "editMessageCaption", response)
        return None
    _warn_caption_fallback(request, str((response or {}).get("description") or ""))
    return await fallback_send_new_message(request)


def _has_no_caption(response: Optional[Dict[str, Any]]) -> bool:
    lowered = str((response or {}).get("description") or "").lower()
    markers = ("no caption", "there is no caption", "message is not a media", "can't edit caption", "can\\u0027t edit caption")
    return any(marker in lowered for marker in markers)


def _warn_caption_fallback(request: EditMessageInput, desc: str) -> None:
    try:
        biz.warn(
            "⚠️ TG 编辑标题失败：将回退为发送新消息。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
            stage="tg_api",
            chat_id=int(request.chat_id),
            message_id=int(request.message_id),
            method="editMessageCaption",
            desc=desc[:200],
        )
    except Exception as exc:
        from core.suppress import suppress

        suppress(site="tg_api:edit_caption:fallback_warn", exc=exc, logger=biz, fallback=None)


async def tg_edit_message_caption_clear_kb(chat_id: int, message_id: int, text: TelegramTextLike) -> Optional[bool]:
    try:
        await tg_clear_keyboard(chat_id, message_id)
    except Exception:
        biz.detail("ℹ️ 清除消息键盘失败：editMessageReplyMarkup API 调用异常。可能原因：消息已被删除或不是机器人发送的消息。影响：旧的按钮可能仍然可点击")
    return await tg_edit_message_caption_kb(chat_id, message_id, text, reply_markup={"inline_keyboard": []})


async def tg_edit_message_clear_kb(chat_id: int, message_id: int, text: TelegramTextLike) -> Optional[bool]:
    try:
        await tg_clear_keyboard(chat_id, message_id)
    except Exception:
        biz.detail("ℹ️ 清除消息键盘失败：editMessageReplyMarkup API 调用异常。可能原因：消息已被删除或不是机器人发送的消息。影响：旧的按钮可能仍然可点击")
    return await tg_edit_message_kb(chat_id, message_id, text, reply_markup={"inline_keyboard": []})


async def tg_clear_keyboard(chat_id: int, message_id: int) -> None:
    if not chat_id or not message_id:
        return
    core_api._tg_audit_max_len()
    try:
        biz.ok("📤 TG 清除键盘", stage="tg_audit", chat_id=int(chat_id), message_id=int(message_id))
    except Exception:
        core_api._warn_ignored_html_parse_mode()
    await core_api._tg_call_json_ordered(
        int(chat_id),
        "editMessageReplyMarkup",
        json_payload={
            "chat_id": int(chat_id),
            "message_id": int(message_id),
            "reply_markup": {"inline_keyboard": []},
        },
        **tg_api_retry_options(log_ctx="tg:editMessageReplyMarkup"),
    )


async def tg_delete_message(chat_id: int, message_id: int) -> None:
    if not chat_id or not message_id:
        return
    core_api._tg_audit_max_len()
    try:
        biz.ok("📤 TG 删除消息", stage="tg_audit", chat_id=int(chat_id), message_id=int(message_id))
    except Exception:
        core_api._warn_ignored_html_parse_mode()
    await core_api._tg_call(
        "deleteMessage",
        {"chat_id": int(chat_id), "message_id": int(message_id)},
    )
