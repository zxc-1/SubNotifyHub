from __future__ import annotations

from importlib import import_module
from typing import Any, Dict, Optional

from core.logging import get_biz_logger
from integrations.telegram_client import TG_CAPTION_LIMIT
from tg_bot.infra.telegram_retry_ops import tg_api_retry_options


class _TelegramApiProxy:
    def __getattr__(self, name: str):
        return getattr(import_module("tg_bot.infra.telegram_api"), name)


core_api = _TelegramApiProxy()

biz = get_biz_logger(__name__)


async def tg_send_photo_ret(
    chat_id: int,
    png_bytes: bytes,
    caption: str = "",
    reply_markup: Optional[Dict[str, Any]] = None,
) -> Optional[int]:
    if not chat_id or not png_bytes:
        return None

    cap = str(caption or "")
    if len(cap) > TG_CAPTION_LIMIT:
        cap = cap[: max(0, TG_CAPTION_LIMIT - 10)] + "\n…(已截断)"

    data = {
        "chat_id": str(int(chat_id)),
        "caption": cap,
        "disable_notification": "false",
    }
    if reply_markup is not None:
        import json as _json

        data["reply_markup"] = _json.dumps(reply_markup, ensure_ascii=False)
    files = {"photo": ("qrcode.png", png_bytes, "image/png")}

    core_api._tg_audit_max_len()
    try:
        biz.ok(
            "📤 TG 发送图片",
            stage="tg_audit",
            chat_id=int(chat_id),
            caption_len=len(str(cap or "")),
            caption_hash=core_api._tg_audit_hash(str(cap or "")),
            has_keyboard=bool(reply_markup is not None),
        )
    except Exception:
        core_api._warn_ignored_html_parse_mode()

    response = await core_api._tg_call_json_ordered(
        int(chat_id),
        "sendPhoto",
        data=data,
        files=files,
        **tg_api_retry_options(log_ctx="tg:sendPhoto"),
    )
    try:
        message_id = int((response or {}).get("result", {}).get("message_id") or 0)
        return message_id or None
    except Exception:
        biz.detail(
            "ℹ️ 解析发送图片响应失败：无法从 Telegram 响应中提取 message_id。可能原因：响应格式异常或图片发送失败。影响：无法追踪此消息，后续操作可能失败"
        )
        return None
