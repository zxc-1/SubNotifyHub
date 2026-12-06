"""Telegram error helpers.

Kept in :mod:`core` so both integrations and application layers can reuse it
without introducing reverse dependencies.
"""

from __future__ import annotations

from typing import Any, Mapping

import httpx

from core.logging import get_biz_logger_adapter

logger = get_biz_logger_adapter(__name__)

# 发消息类接口失败结果上的标记（由 integrations.telegram_client.tg_call_json 写入）：
# - _delivery_unknown：请求可能已经到了 Telegram（5xx、读/写阶段超时、连接中途断开），消息也许已经发出去了，重发可能重复
# - _not_sent：连接都没建起来或请求没写完（见 TG_NOT_SENT_EXC），消息肯定没发出去，可以放心重发
TG_DELIVERY_UNKNOWN_KEY = "_delivery_unknown"
TG_NOT_SENT_KEY = "_not_sent"

# 请求还没发出去就失败的异常：建连失败/建连超时/等不到连接池空位/代理没建起隧道/请求没写完。
# - ProxyError：httpcore 只在 HTTP 代理回绝 CONNECT 或 SOCKS 握手失败时抛，这时请求还没写到 Telegram。
# - WriteError：httpcore 的 HTTP/1.1 写请求时遇到写失败会吞掉、接着读响应（httpcore/_async/http11.py 的 except WriteError），
#   能抛到这里的只有请求写完之前的失败（如 SOCKS5 握手）。前提是不开 HTTP/2：HTTP/2 读响应时也要写控制帧，写失败可能在请求发完之后。
# - WriteTimeout 不算：超时只是不等了，没写完的部分还在 asyncio 的发送缓冲里，关连接前可能照样发完。
TG_NOT_SENT_EXC: tuple[type[Exception], ...] = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout, httpx.ProxyError, httpx.WriteError)


def tg_delivery_unknown(data: Any) -> bool:
    return isinstance(data, Mapping) and data.get(TG_DELIVERY_UNKNOWN_KEY) is True


def tg_not_sent(data: Any) -> bool:
    return isinstance(data, Mapping) and data.get(TG_NOT_SENT_KEY) is True


def tg_extract_error(data: Mapping[str, Any] | None, *, fallback: str = "") -> str:
    """Extract human-readable description from Telegram API JSON."""
    if not data:
        return str(fallback or "")
    try:
        desc = str(data.get("description") or "")
        if desc:
            return desc
    except (AttributeError, TypeError, KeyError) as e:
        logger.detail(f"Telegram错误信息提取失败 - 数据类型={type(data).__name__}, 原因={type(e).__name__}")
    return str(fallback or "")


def tg_extract_retry_after(data: Mapping[str, Any] | None) -> float | None:
    """Extract Telegram `parameters.retry_after` (seconds) from error JSON.

    Telegram 429 responses often include:
        {"ok": false, "error_code": 429, "description": "...", "parameters": {"retry_after": 3}}
    """
    if not data:
        return None
    try:
        params = data.get("parameters") if isinstance(data, Mapping) else None
        if not params or not isinstance(params, Mapping):
            return None
        ra = params.get("retry_after")
        if ra is None:
            return None
        # Telegram uses seconds (int)
        sec = float(ra)
        if sec < 0:
            sec = 0.0
        return sec
    except (ValueError, TypeError, KeyError, AttributeError) as e:
        logger.detail(f"Telegram重试时间提取失败 - 数据类型={type(data).__name__}, 原因={type(e).__name__}")
        return None
