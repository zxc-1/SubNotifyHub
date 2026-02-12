from __future__ import annotations

"""Telegram Bot API helpers.

Keeping Telegram API wrappers in a dedicated module makes it easier to reuse them
across tg_bot flows (share flow, 115 flow, menus) while keeping each file smaller.

All methods are best-effort (they should not crash the bot if Telegram API fails).
"""

import asyncio
import json
import hashlib
import time
from typing import Any, Dict, Optional, Tuple, Union

from core.logging import get_biz_logger
from core.http import get_http_client
from core.http import async_request_with_retry_json
from core.rate_limiter import get_telegram_limiter

from integrations.telegram_client import (
    TG_CAPTION_LIMIT,
    split_tg_text,
    tg_call_json as core_tg_call_json,
    tg_extract_error,
)

from settings.urls import get_telegram_api_url
from ports.settings_provider import get_settings
from settings.timeouts import TimeoutCategory, get_timeout
from settings.retries import RetryCategory, get_retry_config
from .outbox import OUTBOX
from tg_bot.common.outmsg import TgOutMessage

biz = get_biz_logger(__name__)


def _tg_audit_max_len() -> int:
    """Return max_len for Telegram audit logging.

    Audit logging is ALWAYS enabled (per user request). Only length is configurable.
    """
    try:
        s = get_settings()
        ml = getattr(s, "TG_BOT_AUDIT_MAX_LEN", 2000)
        try:
            max_len = int(ml) if ml is not None else 2000
        except (TypeError, ValueError):
            max_len = 2000
        if max_len < 120:
            max_len = 120
        return max_len
    except Exception as e:
        biz.detail("ignored exception in _tg_audit_max_len", exc_info=True)
        return 2000


def _tg_audit_trim(s: str, max_len: int) -> str:
    ss = str(s or "")
    ss = ss.replace("\r", "").rstrip("\n")
    if max_len and len(ss) > max_len:
        return ss[: max(0, max_len - 1)] + "…"
    return ss

def _tg_audit_hash(s: str) -> str:
    s2 = str(s or "")
    if not s2:
        return ""
    return hashlib.sha1(s2.encode("utf-8")).hexdigest()[:10]



# Get default retry config for Telegram API
_TG_RETRY = get_retry_config(RetryCategory.TG_API)

_LAST_UPDATES_ERR_TS = 0.0  # throttle noisy errors

def _throttled_tg_updates_err(msg: str, *, interval_sec: float = 30.0) -> None:
    """Throttle noisy getUpdates errors to avoid log spam."""
    global _LAST_UPDATES_ERR_TS
    try:
        now = time.time()
    except OSError as e:
        biz.detail(
            "ℹ️ 获取系统时间失败：time.time() 调用异常。"
            "可能原因：系统时钟服务异常或资源不足。"
            "影响：日志节流功能可能失效",
            错误=str(e),
        )
        now = 0.0
    try:
        if now and (now - float(_LAST_UPDATES_ERR_TS)) < float(interval_sec):
            return
    except (ValueError, TypeError) as e:
        biz.detail(
            "ℹ️ 日志节流检查失败：无法比较时间戳。"
            "可能原因：时间戳值格式异常。"
            "影响：可能产生重复的错误日志",
            错误=str(e),
        )
        pass
    _LAST_UPDATES_ERR_TS = now
    try:
        biz.warning("⚠️ 获取 Telegram 新消息失败：轮询将继续", stage="tg_get_updates", error_msg=(msg or '')[:300], interval_sec=interval_sec)
    except (ValueError, TypeError, AttributeError) as e:
        biz.detail(
            "ℹ️ 记录警告日志失败：无法格式化或输出警告消息。"
            "可能原因：日志系统异常或消息格式错误。"
            "影响：部分错误信息可能未被记录",
            错误=str(e),
        )
        pass


TextLike = Union[str, TgOutMessage]


def _resolve_token(token: Optional[str] = None) -> str:
    if token is not None:
        return str(token or '').strip()
    s = get_settings()
    return str(getattr(s, 'TG_BOT_TOKEN', '') or '').strip()


def _coerce_text_and_markup(
    text: TextLike,
    reply_markup: Optional[Dict[str, Any]] = None,
) -> Tuple[str, Optional[Dict[str, Any]]]:
    """Coerce outgoing message into (text, reply_markup).

    Root fix for "TgOutMessage(...)" leaking into Telegram:
    we *never* stringify arbitrary objects.
    """
    if isinstance(text, TgOutMessage):
        t = str(text.text or "")
        rm = reply_markup if reply_markup is not None else text.reply_markup
        return t, rm
    if isinstance(text, str):
        return text, reply_markup

    # Unexpected type: do not leak repr to users.
    biz.fail("❌ 发送 Telegram 消息失败：消息内容类型错误，已返回错误提示给用户", stage="tg_send", text_type=type(text).__name__)
    return "⚠️ 内部错误：消息类型非法", None

def _split_tg_text(msg: str) -> list[str]:
    # Use SOFT_LIMIT to reduce risk of Telegram rejecting the message due to markup/emoji.
    return split_tg_text(str(msg or ""))


def _needs_html_parse_mode(s: str) -> bool:
    """Heuristic: enable HTML parse_mode only when we intentionally include HTML anchors.

    This keeps the default behavior unchanged for normal plain-text messages.
    """
    t = str(s or "")
    return ("<a href=\"" in t) and ("</a>" in t)




async def _tg_call(method: str, payload: Dict[str, Any], *, token: Optional[str] = None) -> None:
    tok = _resolve_token(token)
    if not tok:
        biz.warning("⚠️ 无法发送 Telegram 消息：未配置 TG_BOT_TOKEN", stage="tg_api", reason="missing_token")
        return

    # Best-effort; ignore return value.
    try:
        await core_tg_call_json(
            method,
            token=tok,
            json_payload=payload,
            timeout=get_timeout(TimeoutCategory.TG_API),
            max_attempts=_TG_RETRY.max_retries,
            backoff=_TG_RETRY.backoff,
            parse_mode_fallback=True,
            log_ctx=f"tg:{method}",
        )
    except Exception:
        biz.detail(
            "[Telegram API 调用]失败：调用 Telegram Bot API 时发生异常。"
            "可能原因：网络连接中断、API 服务不可用、请求超时、参数格式错误。"
            "影响：消息未能发送到 Telegram，用户不会收到通知",
            method=method
        )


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
    log_ctx: str = '',
) -> Optional[Dict[str, Any]]:
    """Call Telegram Bot API and return JSON (or None).

    - For normal methods, pass json_payload.
    - For multipart (sendPhoto), pass data + files.

    Best-effort: return None on failure, but log enough details for troubleshooting.
    """
    tok = _resolve_token(token)
    if not tok:
        biz.warning("⚠️ 无法发送 Telegram 消息：未配置 TG_BOT_TOKEN", stage="tg_api", reason="missing_token")
        return None

    try:
        if files is not None or data is not None:
            r = await core_tg_call_json(
                method,
                token=tok,
                data=data or {},
                files=files or {},
                timeout=float(timeout or 20.0),
                max_attempts=int(max_attempts or 3),
                backoff=backoff,
                parse_mode_fallback=True,
                log_ctx=log_ctx or f"tg:{method}",
            )
        else:
            r = await core_tg_call_json(
                method,
                token=tok,
                json_payload=json_payload or {},
                timeout=float(timeout or 20.0),
                max_attempts=int(max_attempts or 3),
                backoff=backoff,
                parse_mode_fallback=True,
                log_ctx=log_ctx or f"tg:{method}",
            )

        # Preserve existing logging behavior for benign cases.
        if r and r.get("ok") is not True:
            desc = tg_extract_error(r, fallback="")
            if "message is not modified" in (desc or "").lower():
                biz.detail("Telegram API 消息未修改", stage="tg_api", method=method)
            else:
                biz.warning("⚠️ Telegram API 调用失败", stage="tg_api", method=method, desc=(desc or '')[:200])
        return r
    except Exception:
        biz.fail("❌ Telegram API 调用异常", stage="tg_api", method=method, log_ctx=log_ctx or f"tg:{method}", exc_info=True)
        return None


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
    """Call Telegram API with per-chat ordering (OUTBOX) and 429 handling."""

    async def _do_once() -> Optional[Dict[str, Any]]:
        return await _tg_call_json(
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

    async def _do_with_429() -> Optional[Dict[str, Any]]:
        attempt = 0
        while True:
            r = await _do_once()
            if not r:
                return r
            if r.get("ok") is True:
                return r
            try:
                ec = int(r.get("error_code") or 0)
            except (ValueError, TypeError, AttributeError) as e:
                biz.detail(
                    "ℹ️ 解析 Telegram 错误码失败：无法从响应中提取 error_code。"
                    "可能原因：响应格式异常或字段缺失。"
                    "影响：无法判断是否需要重试",
                    错误=str(e),
                )
                ec = 0
            if ec != 429 or attempt >= int(retry_429 or 0):
                return r
            ra = 0
            try:
                ra = int(((r.get("parameters") or {}).get("retry_after")) or 0)
            except (ValueError, TypeError, AttributeError) as e:
                biz.detail(
                    "ℹ️ 解析 Telegram 重试等待时间失败：无法从响应中提取 retry_after。"
                    "可能原因：响应格式异常或字段缺失。"
                    "影响：将使用默认等待时间 1 秒",
                    错误=str(e),
                )
                ra = 0
            # Retry-After is in seconds.
            if ra <= 0:
                ra = 1
            await asyncio.sleep(min(float(ra), 30.0))
            attempt += 1

    return await OUTBOX.submit(int(chat_id), _do_with_429, label=method)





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
    log_ctx: str = '',
) -> Optional[Dict[str, Any]]:
    """Public wrapper for Telegram Bot API calls (JSON).

    Supports token override (useful for polling token switches).

    Returns the parsed JSON dict (even on non-200) or None on hard failures.
    """
    return await _tg_call_json(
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
    """Send message(s) using an explicit token.

    Mostly used by polling to send notices when token has switched.
    """
    if not chat_id:
        return None
    text2, rm2 = _coerce_text_and_markup(text, reply_markup)
    chunks = _split_tg_text(text2)
    if not chunks:
        return None
    first_mid: Optional[int] = None
    for i, chunk in enumerate(chunks):
        payload: Dict[str, Any] = {
            'chat_id': int(chat_id),
            'text': chunk,
            'disable_web_page_preview': True,
        }
        if i == 0 and rm2 is not None:
            payload['reply_markup'] = rm2
        r = await _tg_call_json_ordered(int(chat_id), 'sendMessage', token=token, json_payload=payload, timeout=12.0, max_attempts=2, backoff=(0.0, 0.6), log_ctx='tg:sendMessage')
        if i == 0:
            try:
                first_mid = int((r or {}).get('result', {}).get('message_id') or 0) or None
            except (ValueError, TypeError, AttributeError) as e:
                biz.detail(
                    "ℹ️ 解析消息 ID 失败：无法从 Telegram 响应中提取 message_id。"
                    "可能原因：响应格式异常或发送失败。"
                    "影响：无法追踪此消息，后续编辑/删除操作可能失败",
                    错误=str(e),
                )
                first_mid = None
    return first_mid


async def tg_get_updates(
    token: str,
    *,
    offset: int,
    timeout: int,
    limit: int = 50,
    allowed_updates: Optional[list[str]] = None,
) -> list[Dict[str, Any]]:
    """Long-poll Telegram getUpdates with retry & proper timeouts.

    Returns a list of updates (dicts). Best-effort: return [] on errors.
    """
    tok = _resolve_token(token)
    if not tok:
        return []
    au = allowed_updates or ['message', 'callback_query']
    params = {
        'offset': int(offset),
        'limit': int(limit),
        'timeout': int(timeout),
        'allowed_updates': json.dumps(au),
    }
    url = get_telegram_api_url(tok, 'getUpdates')
    client = await get_http_client()
    limiter = get_telegram_limiter()
    await limiter.wait()
    data: Dict[str, Any] = {}
    try:
        # HTTP timeout must exceed long-poll timeout
        status_code, data_any, _snip = await async_request_with_retry_json(
            client,
            'GET',
            url,
            params=params,
            timeout=float(int(timeout) + 15),
            max_attempts=2,
            backoff=(0.0, 1.0),
            log_ctx='tg:getUpdates',
            text_snip_len=0,
        )

        data = data_any if isinstance(data_any, dict) else {}

        if (status_code != 200) or (data.get('ok') is not True):
            try:
                ra = float(((data or {}).get('parameters') or {}).get('retry_after') or 0)
                if ra > 0:
                    await asyncio.sleep(min(ra, 20.0))
            except (ValueError, TypeError, AttributeError) as e:
                biz.detail(
                    "ℹ️ 解析 getUpdates 重试等待时间失败：无法从响应中提取 retry_after。"
                    "可能原因：响应格式异常或字段缺失。"
                    "影响：将立即重试，可能触发频率限制",
                    错误=str(e),
                )
                pass
            # Surface error (throttled) for easier troubleshooting
            _throttled_tg_updates_err(f"api_not_ok:{tg_extract_error(data)}")
            return []
    except Exception as e:
        biz.detail(
            "ℹ️ 获取 Telegram 更新请求失败：HTTP 请求过程中发生异常。"
            "可能原因：网络连接中断、DNS 解析失败或 Telegram 服务不可用。"
            "影响：本次轮询未获取到新消息，将在下次循环重试",
        )
        _throttled_tg_updates_err(f"request_failed:{type(e).__name__}")
        return []
    res = data.get('result') or []
    if isinstance(res, list):
        return [u for u in res if isinstance(u, dict)]
    return []


async def tg_send_message_ret(chat_id: int, text: TextLike, reply_markup: Optional[Dict[str, Any]] = None) -> Optional[int]:
    """Send message(s) and return the first Telegram message_id (or None)."""
    if not chat_id:
        return None

    text2, rm2 = _coerce_text_and_markup(text, reply_markup)
    chunks = _split_tg_text(text2)
    if not chunks:
        return None

    first_mid: Optional[int] = None
    audit_max = _tg_audit_max_len()
    for i, chunk in enumerate(chunks):
        payload: Dict[str, Any] = {
            "chat_id": int(chat_id),
            "text": chunk,
            "disable_web_page_preview": True,
        }
        if _needs_html_parse_mode(chunk):
            payload["parse_mode"] = "HTML"
        # Only the first message carries keyboard; otherwise it gets messy.
        if i == 0 and rm2 is not None:
            payload["reply_markup"] = rm2

        # 审计日志：默认开启（可截断）
        try:
            biz.ok(
                "📤 TG 发送消息",
                stage="tg_audit",
                chat_id=int(chat_id),
                chunk_index=i,
                text_len=len(str(chunk or "")),
                text_hash=_tg_audit_hash(str(chunk or "")),
                has_keyboard=bool(i == 0 and rm2 is not None),
            )
        except Exception as e:
            biz.detail("ignored exception in _needs_html_parse_mode", exc_info=True)
            pass

        r = await _tg_call_json_ordered(int(chat_id), "sendMessage", json_payload=payload)
        if i == 0:
            try:
                first_mid = int((r or {}).get("result", {}).get("message_id") or 0) or None
                try:
                    biz.ok(
                        "✅ TG 发送消息成功",
                        stage="tg_audit",
                        chat_id=int(chat_id),
                        message_id=first_mid,
                    )
                except Exception as e:
                    biz.detail("ignored exception in _needs_html_parse_mode", exc_info=True)
                    pass
            except (ValueError, TypeError, AttributeError) as e:
                biz.detail(
                    "ℹ️ 解析发送消息响应失败：无法从 Telegram 响应中提取 message_id。"
                    "可能原因：响应格式异常或消息发送失败。"
                    "影响：无法追踪此消息，后续编辑/删除操作可能失败",
                    错误=str(e),
                )
                first_mid = None
    return first_mid


async def tg_send_photo_ret(chat_id: int, png_bytes: bytes, caption: str = "", reply_markup: Optional[Dict[str, Any]] = None) -> Optional[int]:
    """Send a photo (bytes) and return message_id (or None)."""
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
    files = {
        "photo": ("qrcode.png", png_bytes, "image/png"),
    }
    audit_max = _tg_audit_max_len()
    try:
        biz.ok(
            "📤 TG 发送图片",
            stage="tg_audit",
            chat_id=int(chat_id),
            caption_len=len(str(cap or "")),
            caption_hash=_tg_audit_hash(str(cap or "")),
            has_keyboard=bool(reply_markup is not None),
        )
    except Exception as e:
        biz.detail("ignored exception in _needs_html_parse_mode", exc_info=True)
        pass
    r = await _tg_call_json_ordered(int(chat_id), "sendPhoto", data=data, files=files)
    try:
        mid = int((r or {}).get("result", {}).get("message_id") or 0)
        return mid or None
    except Exception:
        biz.detail(
            "ℹ️ 解析发送图片响应失败：无法从 Telegram 响应中提取 message_id。"
            "可能原因：响应格式异常或图片发送失败。"
            "影响：无法追踪此消息，后续操作可能失败",
        )
        return None


async def tg_send_message(chat_id: int, text: TextLike, reply_markup: Optional[Dict[str, Any]] = None) -> None:
    """Send message(s), best-effort."""
    await tg_send_message_ret(chat_id, text, reply_markup=reply_markup)


async def tg_answer_callback(callback_query_id: str, text: TextLike) -> None:
    payload = {
        "callback_query_id": callback_query_id,
        "text": _coerce_text_and_markup(text, None)[0],
        "show_alert": False,
    }
    audit_max = _tg_audit_max_len()
    try:
        biz.ok(
            "📤 TG 回复回调",
            stage="tg_audit",
            callback_id=str(callback_query_id or "")[:32] or None,
            text_len=len(str(payload.get("text") or "")),
            text_hash=_tg_audit_hash(str(payload.get("text") or "")),
        )
    except Exception as e:
        biz.detail("ignored exception in _needs_html_parse_mode", exc_info=True)
        pass
    await _tg_call("answerCallbackQuery", payload)


async def tg_edit_message(chat_id: int, message_id: int, text: TextLike) -> None:
    """Edit a bot message text; fallback to sending a new message if edit fails.

    Telegram only allows editing messages sent by the bot itself. If callers pass a
    user message_id (common for /start, /help, etc.), edit will fail; we fallback.
    """
    if not chat_id:
        return
    if not message_id:
        await tg_send_message(chat_id, text)
        return
    text2, rm2 = _coerce_text_and_markup(text, None)
    audit_max = _tg_audit_max_len()
    try:
        biz.ok(
            "📤 TG 编辑消息",
            stage="tg_audit",
            chat_id=int(chat_id),
            message_id=int(message_id),
            text_len=len(str(text2 or "")),
            text_hash=_tg_audit_hash(str(text2 or "")),
        )
    except Exception as e:
        biz.detail("ignored exception in _needs_html_parse_mode", exc_info=True)
        pass
    if rm2 is not None:
        # If a keyboard is present, use the kb-aware editor.
        await tg_edit_message_kb(chat_id, message_id, text2, reply_markup=rm2)
        return

    payload: Dict[str, Any] = {
        "chat_id": int(chat_id),
        "message_id": int(message_id),
        "text": str(text2 or ""),
        "disable_web_page_preview": True,
    }
    if _needs_html_parse_mode(str(text2 or "")):
        payload["parse_mode"] = "HTML"
    r = await _tg_call_json_ordered(int(chat_id), "editMessageText", json_payload=payload)
    if not r:
        await tg_send_message(chat_id, text)
        return
    if r.get("ok") is True:
        return
    desc = str(r.get("description") or "")
    if "message is not modified" in desc.lower():
        # Nothing to do; avoid spamming a duplicate message.
        return

    # If the target message is a photo/video/etc. with a caption, try editing caption.
    try:
        payload2: Dict[str, Any] = {
            "chat_id": int(chat_id),
            "message_id": int(message_id),
            "caption": str(text2 or ""),
        }
        r2 = await _tg_call_json_ordered(int(chat_id), "editMessageCaption", json_payload=payload2)
        if r2 and r2.get("ok") is True:
            return
        if r2:
            desc2 = str(r2.get("description") or "")
            if "message is not modified" in desc2.lower():
                return
    except Exception:
        biz.detail(
            "ℹ️ 编辑消息标题失败：editMessageCaption API 调用异常。"
            "可能原因：消息不是媒体类型或已被删除。"
            "影响：将回退到发送新消息",
        )

    await tg_send_message(chat_id, text)


async def tg_edit_message_kb(chat_id: int, message_id: int, text: TextLike, reply_markup: Optional[Dict[str, Any]] = None) -> None:
    """Edit a bot message text + keyboard; fallback to sending a new message if edit fails."""
    if not chat_id:
        return
    if not message_id:
        await tg_send_message(chat_id, text, reply_markup=reply_markup)
        return
    text2, rm2 = _coerce_text_and_markup(text, reply_markup)
    audit_max = _tg_audit_max_len()
    try:
        biz.ok(
            "📤 TG 编辑消息(带键盘)",
            stage="tg_audit",
            chat_id=int(chat_id),
            message_id=int(message_id),
            text_len=len(str(text2 or "")),
            text_hash=_tg_audit_hash(str(text2 or "")),
            has_keyboard=bool(rm2 is not None),
        )
    except Exception as e:
        biz.detail("ignored exception in _needs_html_parse_mode", exc_info=True)
        pass
    payload: Dict[str, Any] = {
        "chat_id": int(chat_id),
        "message_id": int(message_id),
        "text": str(text2 or ""),
        "disable_web_page_preview": True,
    }
    if _needs_html_parse_mode(str(text2 or "")):
        payload["parse_mode"] = "HTML"
    if rm2 is not None:
        payload["reply_markup"] = rm2
    r = await _tg_call_json_ordered(int(chat_id), "editMessageText", json_payload=payload)
    if r and r.get("ok") is True:
        return
    if r:
        desc = str(r.get("description") or "")
        if "message is not modified" in desc.lower():
            return

    # Try edit caption (photo/video/etc.) with keyboard.
    try:
        payload2: Dict[str, Any] = {
            "chat_id": int(chat_id),
            "message_id": int(message_id),
            "caption": str(text2 or ""),
        }
        if rm2 is not None:
            payload2["reply_markup"] = rm2
        r2 = await _tg_call_json_ordered(int(chat_id), "editMessageCaption", json_payload=payload2)
        if r2 and r2.get("ok") is True:
            return
        if r2:
            desc2 = str(r2.get("description") or "")
            if "message is not modified" in desc2.lower():
                return
    except Exception:
        biz.detail(
            "ℹ️ 编辑消息标题（带键盘）失败：editMessageCaption API 调用异常。"
            "可能原因：消息不是媒体类型、已被删除或键盘格式错误。"
            "影响：将回退到发送新消息",
        )

    # Fallback to sending a new message.
    await tg_send_message(chat_id, text2, reply_markup=rm2)


async def tg_edit_message_clear_kb(chat_id: int, message_id: int, text: TextLike) -> None:
    """Edit message text and explicitly remove any existing inline keyboard.

    Telegram keeps the previous inline keyboard if editMessageText is called
    without reply_markup. For flows that *finish* or *close* a session we should
    actively clear the keyboard to avoid stale buttons being clickable.

    v18: Always clear keyboard *first* (editMessageReplyMarkup). This is much
    more reliable for photo/video messages: even if caption/text edit fails and
    we fall back to sending a new message, the old buttons won't remain.
    """
    try:
        await tg_clear_keyboard(chat_id, message_id)
    except Exception:
        biz.detail(
            "ℹ️ 清除消息键盘失败：editMessageReplyMarkup API 调用异常。"
            "可能原因：消息已被删除或不是机器人发送的消息。"
            "影响：旧的按钮可能仍然可点击",
        )
    await tg_edit_message_kb(chat_id, message_id, text, reply_markup={"inline_keyboard": []})


async def tg_clear_keyboard(chat_id: int, message_id: int) -> None:
    """Remove inline keyboard of an existing bot message (best-effort).

    This keeps the message text unchanged.
    """
    if not chat_id or not message_id:
        return
    _audit_max = _tg_audit_max_len()
    try:
        biz.ok(
            "📤 TG 清除键盘",
            stage="tg_audit",
            chat_id=int(chat_id),
            message_id=int(message_id),
        )
    except Exception as e:
        biz.detail("ignored exception in _needs_html_parse_mode", exc_info=True)
        pass
    payload: Dict[str, Any] = {
        "chat_id": int(chat_id),
        "message_id": int(message_id),
        "reply_markup": {"inline_keyboard": []},
    }
    await _tg_call_json_ordered(int(chat_id), "editMessageReplyMarkup", json_payload=payload)


async def tg_delete_message(chat_id: int, message_id: int) -> None:
    """Delete a Telegram message (best-effort)."""
    if not chat_id or not message_id:
        return
    _audit_max = _tg_audit_max_len()
    try:
        biz.ok(
            "📤 TG 删除消息",
            stage="tg_audit",
            chat_id=int(chat_id),
            message_id=int(message_id),
        )
    except Exception as e:
        biz.detail("ignored exception in _needs_html_parse_mode", exc_info=True)
        pass
    payload: Dict[str, Any] = {
        "chat_id": int(chat_id),
        "message_id": int(message_id),
    }
    await _tg_call("deleteMessage", payload)
