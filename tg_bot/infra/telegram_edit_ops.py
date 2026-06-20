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
    if response is None:
        return None
    if await try_markup_edit(
        request,
        detail_message="ℹ️ 编辑消息标题失败：editMessageCaption API 调用异常。可能原因：消息不是媒体类型或已被删除。影响：将回退到发送新消息",
    ):
        return True
    return await fallback_send_new_message(request)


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
    if response is None:
        return None
    if await try_markup_edit(
        request,
        detail_message=(
            "ℹ️ 编辑消息标题（带键盘）失败：editMessageCaption API 调用异常。可能原因：消息不是媒体类型、已被删除或键盘格式错误。影响：将回退到发送新消息"
        ),
    ):
        return True
    return await fallback_send_new_message(request)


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
    if response is None:
        return None
    if response and response.get("ok") is True:
        return True
    if response:
        desc = str(response.get("description") or "")
        if "message is not modified" in desc.lower():
            return True
        lowered = desc.lower()
        if (
            "no caption" in lowered
            or "there is no caption" in lowered
            or "message is not a media" in lowered
            or "can't edit caption" in lowered
            or "can\\u0027t edit caption" in lowered
        ):
            return await tg_edit_message_kb(chat_id, message_id, text2, reply_markup=rm2)
        try:
            biz.warn(
                "⚠️ TG 编辑标题失败：将回退为发送新消息。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。",
                stage="tg_api",
                chat_id=int(chat_id),
                message_id=int(message_id),
                method="editMessageCaption",
                desc=desc[:200],
            )
        except Exception as exc:
            from core.suppress import suppress

            suppress(site="tg_api:edit_caption:fallback_warn", exc=exc, logger=biz, fallback=None)

    await core_api.tg_send_message(chat_id, text2, reply_markup=rm2)
    return True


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
