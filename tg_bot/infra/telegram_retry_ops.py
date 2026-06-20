from __future__ import annotations

import asyncio
import json
import random
from importlib import import_module
from typing import Any, Dict, Optional, Tuple

import httpx

from core.http import async_request_with_retry_json, get_http_client
from core.logging import get_biz_logger
from core.rate_limiter import get_telegram_limiter
from integrations.telegram_client import tg_call_json as core_tg_call_json
from integrations.telegram_client import tg_extract_error
from settings.retries import RetryCategory, get_retry_config
from settings.timeouts import TimeoutCategory, get_timeout
from settings.urls import get_telegram_api_url

from .outbox import OUTBOX
from .telegram_audit_ops import throttled_tg_updates_err


class _TelegramApiProxy:
    def __getattr__(self, name: str):
        return getattr(import_module("tg_bot.infra.telegram_api"), name)


core_api = _TelegramApiProxy()

biz = get_biz_logger(__name__)


def tg_api_retry_options(*, log_ctx: str = "") -> dict[str, Any]:
    retry_config = get_retry_config(RetryCategory.TG_API)
    return {
        "timeout": get_timeout(TimeoutCategory.TG_API),
        "max_attempts": retry_config.max_retries,
        "backoff": retry_config.backoff,
        "log_ctx": log_ctx,
    }


async def tg_call(method: str, payload: Dict[str, Any], *, token: Optional[str] = None) -> None:
    tok = core_api._resolve_token(token)
    if not tok:
        biz.warn(
            "⚠️ Telegram 消息发送已跳过：未配置 TG_BOT_TOKEN，无法调用 Bot API。请配置 TG_BOT_TOKEN 后重启或热重载。",
            stage="tg_api",
            reason="missing_token",
        )
        return

    try:
        await core_tg_call_json(
            method,
            token=tok,
            json_payload=payload,
            **tg_api_retry_options(log_ctx=f"tg:{method}"),
            parse_mode_fallback=True,
        )
    except Exception:
        biz.detail(
            "[Telegram API 调用]失败：调用 Telegram Bot API 时发生异常。"
            "可能原因：网络连接中断、API 服务不可用、请求超时、参数格式错误。"
            "影响：消息未能发送到 Telegram，用户不会收到通知",
            method=method,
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
    tok = core_api._resolve_token(token)
    if not tok:
        biz.warn(
            "⚠️ Telegram API 调用已跳过：未配置 TG_BOT_TOKEN，无法发送消息/图片。请配置 TG_BOT_TOKEN 后重试。",
            stage="tg_api",
            reason="missing_token",
        )
        return None

    try:
        if files is not None or data is not None:
            response = await core_tg_call_json(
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
            response = await core_tg_call_json(
                method,
                token=tok,
                json_payload=json_payload or {},
                timeout=float(timeout or 20.0),
                max_attempts=int(max_attempts or 3),
                backoff=backoff,
                parse_mode_fallback=True,
                log_ctx=log_ctx or f"tg:{method}",
            )

        if response and response.get("ok") is not True:
            desc = tg_extract_error(response, fallback="")
            if "message is not modified" in (desc or "").lower():
                biz.detail("Telegram API 消息未修改", stage="tg_api", 方法=method)
            else:
                biz.warn(
                    "⚠️ Telegram API 调用失败：Bot API 返回非 ok 响应（method=%s）。建议检查参数/限流/网络后重试。",
                    method,
                    stage="tg_api",
                    method=method,
                    desc=(desc or "")[:200],
                )
        return response
    except Exception:
        biz.fail(
            "❌ Telegram API 调用异常：调用 Bot API 时发生未捕获异常（method=%s）。建议检查 Telegram 连通性/代理/超时配置。",
            method,
            stage="tg_api",
            method=method,
            log_ctx=log_ctx or f"tg:{method}",
            exc_info=True,
        )
        return None


async def tg_call_json_ordered(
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
    async def _do_once() -> Optional[Dict[str, Any]]:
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

    async def _do_with_429() -> Optional[Dict[str, Any]]:
        attempt = 0
        while True:
            response = await _do_once()
            if not response or response.get("ok") is True:
                return response

            try:
                error_code = int(response.get("error_code") or 0)
            except (AttributeError, TypeError, ValueError) as exc:
                biz.detail(
                    "ℹ️ 解析 Telegram 错误码失败：无法从响应中提取 error_code。可能原因：响应格式异常或字段缺失。影响：无法判断是否需要重试",
                    错误=str(exc),
                )
                error_code = 0

            if error_code != 429 or attempt >= int(retry_429 or 0):
                return response

            try:
                retry_after = int(((response.get("parameters") or {}).get("retry_after")) or 0)
            except (AttributeError, TypeError, ValueError) as exc:
                biz.detail(
                    "ℹ️ 解析 Telegram 重试等待时间失败：无法从响应中提取 retry_after。可能原因：响应格式异常或字段缺失。影响：将使用默认等待时间 1 秒",
                    错误=str(exc),
                )
                retry_after = 0

            await asyncio.sleep(min(float(retry_after or 1), 30.0))
            attempt += 1

    return await OUTBOX.submit(int(chat_id), _do_with_429, label=method)


async def tg_call_json_public(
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


async def tg_get_updates(
    token: str,
    *,
    offset: int,
    timeout: int,
    limit: int = 50,
    allowed_updates: Optional[list[str]] = None,
) -> list[Dict[str, Any]]:
    tok = core_api._resolve_token(token)
    if not tok:
        return []

    params = {
        "offset": int(offset),
        "limit": int(limit),
        "timeout": int(timeout),
        "allowed_updates": json.dumps(allowed_updates or ["message", "callback_query"]),
    }
    url = get_telegram_api_url(tok, "getUpdates")
    client = await get_http_client()
    limiter = get_telegram_limiter()
    max_attempts = 2
    base_backoff = max(1.0, float(get_retry_config(RetryCategory.TG_API).backoff_base or 1.0))
    data: Dict[str, Any] = {}

    tg_timeout_cfg = float(get_timeout(TimeoutCategory.TG_API))
    connect_timeout = max(6.0, min(15.0, tg_timeout_cfg))
    read_timeout = float(int(timeout) + 20)
    req_timeout = httpx.Timeout(read_timeout + 5.0, connect=connect_timeout, read=read_timeout, write=15.0, pool=connect_timeout)

    for attempt in range(max_attempts):
        await limiter.wait()
        try:
            status_code, data_any, _snip = await async_request_with_retry_json(
                client,
                "GET",
                url,
                params=params,
                timeout=req_timeout,
                max_attempts=1,
                backoff=(0.0, 1.0),
                retry_statuses=set(),
                log_ctx="tg:getUpdates",
                text_snip_len=0,
            )
            data = data_any if isinstance(data_any, dict) else {}

            if status_code == 200 and data.get("ok") is True:
                break

            desc = tg_extract_error(data, fallback="")
            try:
                retry_after = float(((data or {}).get("parameters") or {}).get("retry_after") or 0)
            except (AttributeError, TypeError, ValueError) as exc:
                biz.detail("ℹ️ 解析 getUpdates 的 retry_after 失败：将使用退避重试。", 错误=str(exc))
                retry_after = 0.0

            if attempt < (max_attempts - 1):
                delay = retry_after if retry_after > 0 else (base_backoff * (2**attempt))
                delay = max(1.0, float(delay))
                try:
                    delay += random.SystemRandom().random() * (delay * 0.2)
                except NotImplementedError as exc:
                    biz.warn_once("⚠️ Telegram 轮询抖动随机数失败：将退化为固定退避（不影响继续重试）。", exc=exc)
                delay = min(delay, 20.0)
                biz.warn(
                    "⚠️ 获取 Telegram 新消息失败：getUpdates 返回非成功响应，将等待后重试（将继续轮询，不影响服务运行）。",
                    stage="tg_get_updates",
                    状态码=int(status_code),
                    错误描述=(desc or "")[:200],
                    尝试次数=attempt + 1,
                    最大尝试次数=max_attempts,
                    重试等待秒=round(delay, 2),
                    连接超时秒=round(connect_timeout, 2),
                    读取超时秒=round(read_timeout, 2),
                    原因="tg_getupdates_not_ok",
                    reason="tg_get_updates_not_ok",
                )
                await asyncio.sleep(delay)
                continue

            throttled_tg_updates_err(f"api_not_ok:{desc}")
            return []
        except Exception as exc:
            if attempt < (max_attempts - 1):
                delay = max(1.0, base_backoff * (2**attempt))
                try:
                    delay += random.SystemRandom().random() * (delay * 0.2)
                except NotImplementedError as jitter_exc:
                    biz.warn_once("⚠️ Telegram 轮询抖动随机数失败：将退化为固定退避（不影响继续重试）。", exc=jitter_exc)
                delay = min(delay, 20.0)
                biz.warn(
                    "⚠️ 获取 Telegram 新消息失败：网络/超时异常，将等待后重试。建议：检查出网网络/代理/DNS；若 long-poll 经常超时可调大 TIMEOUT_TG_API。",
                    stage="tg_get_updates",
                    错误类型=type(exc).__name__,
                    错误详情=str(exc)[:200],
                    尝试次数=attempt + 1,
                    最大尝试次数=max_attempts,
                    重试等待秒=round(delay, 2),
                    连接超时秒=round(connect_timeout, 2),
                    读取超时秒=round(read_timeout, 2),
                    原因="tg_getupdates_exception",
                    reason="tg_get_updates_exception",
                )
                await asyncio.sleep(delay)
                continue

            biz.warn(
                "⚠️ 获取 Telegram 新消息失败：重试耗尽，本轮将返回空列表并继续轮询。建议：检查网络/代理设置与 Telegram 连通性。",
                stage="tg_get_updates",
                错误类型=type(exc).__name__,
                错误详情=str(exc)[:200],
                原因="重试耗尽",
                reason="tg_get_updates_retry_exhausted",
            )
            throttled_tg_updates_err(f"request_failed:{type(exc).__name__}")
            return []

    if not data:
        return []
    result = data.get("result") or []
    if isinstance(result, list):
        return [item for item in result if isinstance(item, dict)]
    return []
