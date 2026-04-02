from __future__ import annotations

import hashlib
import time
from typing import Any

from core.logging import get_biz_logger
from ports.settings_provider import get_settings

biz = get_biz_logger(__name__)

IGNORED_HTML_PARSE_MODE_WARN = (
    "⚠️ 已忽略异常并继续执行：_needs_html_parse_mode 内部发生异常，已降级继续（不影响主流程）。建议：如频繁出现请检查该函数实现或上游输入，并结合日志堆栈定位。"
)

IGNORED_TG_AUDIT_WARN = (
    "⚠️ 已忽略异常并继续执行：_tg_audit_max_len 内部发生异常，已降级继续（不影响主流程）。建议：如频繁出现请检查该函数实现或上游输入，并结合日志堆栈定位。"
)

IGNORED_CAPTION_AUDIT_WARN = (
    "⚠️ 已忽略异常并继续执行：tg_edit_message_caption_kb audit 内部发生异常，已降级继续（不影响主流程）。"
    "建议：如频繁出现请检查该函数实现或上游输入，并结合日志堆栈定位。"
)

_LAST_UPDATES_ERR_TS = 0.0


def tg_audit_max_len() -> int:
    try:
        settings = get_settings()
        raw_value = getattr(settings, "TG_BOT_AUDIT_MAX_LEN", 2000)
        try:
            max_len = int(raw_value) if raw_value is not None else 2000
        except (TypeError, ValueError):
            max_len = 2000
        return max(max_len, 120)
    except Exception:
        biz.warn_once(
            IGNORED_TG_AUDIT_WARN,
            key="ignored:_tg_audit_max_len",
            site="_tg_audit_max_len",
            exc_info=True,
        )
        return 2000


def tg_audit_trim(text: str, max_len: int) -> str:
    value = str(text or "").replace("\r", "").rstrip("\n")
    if max_len and len(value) > max_len:
        return value[: max(0, max_len - 1)] + "…"
    return value


def tg_audit_hash(text: str) -> str:
    value = str(text or "")
    if not value:
        return ""
    return hashlib.sha1(value.encode("utf-8")).hexdigest()[:10]


def warn_ignored_html_parse_mode() -> None:
    biz.warn_once(
        IGNORED_HTML_PARSE_MODE_WARN,
        key="ignored:_needs_html_parse_mode",
        site="_needs_html_parse_mode",
        exc_info=True,
    )


def warn_ignored_caption_edit_audit() -> None:
    biz.warn_once(
        IGNORED_CAPTION_AUDIT_WARN,
        key="ignored:tg_edit_message_caption_kb_audit",
        site="tg_edit_message_caption_kb audit",
        exc_info=True,
    )


def throttled_tg_updates_err(msg: str, *, interval_sec: float = 30.0) -> None:
    global _LAST_UPDATES_ERR_TS
    try:
        now = time.time()
    except OSError as exc:
        biz.detail("ℹ️ 获取系统时间失败：time.time() 调用异常。可能原因：系统时钟服务异常或资源不足。影响：日志节流功能可能失效", 错误=str(exc))
        now = 0.0

    try:
        if now and (now - float(_LAST_UPDATES_ERR_TS)) < float(interval_sec):
            return
    except (TypeError, ValueError) as exc:
        biz.detail("ℹ️ 日志节流检查失败：无法比较时间戳。可能原因：时间戳值格式异常。影响：可能产生重复的错误日志", 错误=str(exc))

    _LAST_UPDATES_ERR_TS = now
    try:
        biz.warn(
            "⚠️ 获取 Telegram 新消息失败：getUpdates 发生错误但轮询将继续。建议：检查出网网络/代理是否可用，必要时调大 TIMEOUT_TG_API 并观察是否仍超时。",
            stage="tg_get_updates",
            错误摘要=(msg or "")[:300],
            记录间隔秒=float(interval_sec),
        )
    except (AttributeError, TypeError, ValueError) as exc:
        biz.detail("ℹ️ 记录警告日志失败：无法格式化或输出警告消息。可能原因：日志系统异常或消息格式错误。影响：部分错误信息可能未被记录", 错误=str(exc))


def log_edit_audit(request: Any, *, with_keyboard: bool) -> None:
    tg_audit_max_len()
    try:
        biz.ok(
            "📤 TG 编辑消息(带键盘)" if with_keyboard else "📤 TG 编辑消息",
            stage="tg_audit",
            chat_id=request.chat_id,
            message_id=request.message_id,
            text_len=len(request.text),
            text_hash=tg_audit_hash(request.text),
            has_keyboard=bool(with_keyboard and request.reply_markup is not None),
        )
    except Exception:
        warn_ignored_html_parse_mode()
