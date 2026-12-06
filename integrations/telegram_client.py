"""Shared Telegram Bot API client.

This module is intentionally dependency-light so it can be used by:

- ``notifier/notifiers/telegram.py`` (outbound notifications)
- ``tg_bot/telegram_api.py`` (inbound bot replies / edits)

Common capabilities:

- rate limiting (``core.rate_limiter``)
- retry on transient network errors, 5xx and 429; methods that post a new message
  (see :func:`is_tg_send_method`) only retry when nothing could have been sent
- text splitting helpers
- parse_mode fallback (drop parse_mode when Telegram can't parse entities)
- consistent error extraction for logging / metrics
"""

from __future__ import annotations

import asyncio
import random
from typing import Any, Callable, Dict, Mapping, Optional, Tuple

import httpx

from core.http import async_request_with_retry_json, get_http_client
from core.logging import get_biz_logger
from core.rate_limiter import get_telegram_limiter
from core.telegram_errors import TG_DELIVERY_UNKNOWN_KEY, TG_NOT_SENT_EXC, TG_NOT_SENT_KEY
from core.text_split import split_text
from ports.telegram import TelegramCaller

from .telegram_runtime import build_telegram_api_url

biz = get_biz_logger(__name__)


# -----------------------------------------------------------------------------
# Port adapter
# -----------------------------------------------------------------------------


class TelegramBotCaller(TelegramCaller):
    """A small adapter that implements :class:`ports.telegram.TelegramCaller`.

    This keeps notifier/application code depending on the *port* only.
    """

    def __init__(self, *, token: str = "", timeout: float = 20.0, token_provider: Callable[[], Any] | None = None) -> None:
        self._token = str(token or "").strip()
        self._timeout = float(timeout or 20.0)
        # 给了 token_provider 就每次调用现读：配置页改了 Token 不用重启。
        self._token_provider = token_provider

    async def call_json(
        self,
        method: str,
        *,
        params: Mapping[str, Any] | None = None,
        files: Mapping[str, Any] | None = None,
    ) -> Any:
        token = self._token
        if self._token_provider is not None:
            token = str(self._token_provider() or "").strip()
            if not token:
                # 还没配 Token：和不建 caller 时一样不发，也不在每次调用时报「缺少 token」
                return None
        return await tg_call_json(
            str(method or "").strip(),
            token=token,
            json_payload=dict(params or {}) if not files else None,
            data=dict(params or {}) if files else None,
            files=dict(files or {}) if files else None,
            timeout=self._timeout,
            parse_mode_fallback=True,
            log_ctx=f"port:{method}",
        )


# Telegram limits (approx.)
TG_TEXT_LIMIT = 4096
TG_CAPTION_LIMIT = 1024
TG_TEXT_SOFT_LIMIT = 3900  # keep some room for markup / emoji


_RETRYABLE_STATUS = {429, 500, 502, 503, 504}
_RETRYABLE_EXC = (
    httpx.ConnectTimeout,
    httpx.ReadTimeout,
    httpx.WriteTimeout,
    httpx.ConnectError,
    httpx.RemoteProtocolError,
    httpx.ReadError,
    httpx.WriteError,
    httpx.PoolTimeout,
    # 代理没建起隧道，请求没到 Telegram，和连不上一样处理
    httpx.ProxyError,
)


def split_tg_text(text: str, *, limit: int = TG_TEXT_SOFT_LIMIT) -> list[str]:
    """Split a long Telegram message into safe chunks."""
    return split_text(str(text or ""), limit=int(limit or TG_TEXT_SOFT_LIMIT))


def tg_extract_error(data: Optional[Dict[str, Any]], fallback: str = "") -> str:
    """Extract a human-readable error description from Telegram JSON."""
    if not data:
        return str(fallback or "")
    try:
        desc = str(data.get("description") or "")
        if desc:
            return desc
    except (ValueError, TypeError, AttributeError) as e:
        biz.detail("Telegram 错误描述提取失败", 错误=type(e).__name__)
    return str(fallback or "")


def _is_parse_mode_entity_error(desc: str) -> bool:
    d = (desc or "").lower()
    return "can't parse entities" in d or "can't parse entities" in d or "cant parse entities" in d


def _compute_backoff(attempt: int, backoff: Tuple[float, float]) -> float:
    """Exponential backoff with jitter for transient failures.

    约束（面向线上可观测性与稳定性）：
    - 不允许 0 秒“立即重试”（会在故障窗口里打满请求，放大问题）
    - 默认最小延迟 1.0s，并加入抖动以减少同步重试风暴
    - 上限做保护，避免极端情况下长时间阻塞
    """

    init, step = backoff
    base: float
    if attempt <= 0:
        base = float(init)
        # 如果历史配置给的是 0.0（默认），也不要立即重试。
        if base <= 0:
            base = float(step or 0.0)
    else:
        base = float(step) * (2 ** (attempt - 1))

    # 统一：最小延迟 1s，避免“0s 重试”。
    base = max(1.0, base)

    # 抖动：0~20%（system random）
    try:
        jitter = random.SystemRandom().random() * (base * 0.2)
    except Exception:
        jitter = 0.0

    # 上限保护：Telegram 侧一般不需要超过 60s 的退避（429 会走 retry_after）。
    return min(base + jitter, 60.0)


# 会在聊天里新增一条消息的接口：重发一次群里就多一条。sendChatAction 只是「正在输入」提示，重复无害，不算。
_TG_SEND_METHOD_EXTRA = frozenset({"copymessage", "copymessages", "forwardmessage", "forwardmessages"})


def is_tg_send_method(method: str) -> bool:
    """Whether ``method`` posts a new message, so a blind retry may duplicate it."""
    name = str(method or "").strip().lstrip("/").lower()
    if name == "sendchataction":
        return False
    return name.startswith("send") or name in _TG_SEND_METHOD_EXTRA


def _exc_desc(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {str(exc)[:160]}"


def _delivery_unknown_result(method: str, log_ctx: str, *, status_code: int, data_json: Dict[str, Any], desc: str, error: str = "") -> Dict[str, Any]:
    biz.warn(
        "⚠️ Telegram 发送结果不明：请求可能已经到了 Telegram，消息也许已经发出去了，为避免重复不再自动重发。建议：先到对应聊天里核对，没收到再手动补发。",
        方法=str(method or ""),
        上下文=str(log_ctx or ""),
        状态码=int(status_code or 0),
        错误=error or None,
        描述=(desc or "")[:160],
        原因="发送结果不明",
        reason="tg_send_delivery_unknown",
    )
    result = dict(data_json or {})
    result["ok"] = False
    result["description"] = result.get("description") or desc
    result["_status"] = int(status_code or 0)
    result[TG_DELIVERY_UNKNOWN_KEY] = True
    return result


def _not_sent_result(exc: BaseException) -> Dict[str, Any]:
    return {"ok": False, "description": _exc_desc(exc), "_status": 0, TG_NOT_SENT_KEY: True}


async def tg_call_json(  # noqa: C901  # modularity: ignore
    method: str,
    *,
    token: str,
    json_payload: Dict[str, Any] | None = None,
    data: Dict[str, Any] | None = None,
    files: Dict[str, Any] | None = None,
    timeout: float = 20.0,
    max_attempts: int = 3,
    backoff: Tuple[float, float] = (0.0, 1.0),
    parse_mode_fallback: bool = False,
    log_ctx: str = "",
) -> Optional[Dict[str, Any]]:
    """Call Telegram Bot API and return parsed JSON.

    Returns:
      - dict: Telegram response JSON (including on non-200 when parsable)
      - None: hard failure (httpx error, unexpected exception)

    Methods that post a new message (:func:`is_tg_send_method`) never resend once the
    request may have reached Telegram. They retry only on 429 and on failures before the
    request was fully written (``core.telegram_errors.TG_NOT_SENT_EXC``). Their failures always come
    back as a dict with ``ok`` False and ``_status`` (0 for network errors):
      - 5xx / read failure, write timeout or protocol failure: ``_delivery_unknown`` True, no retry
      - not-sent retries exhausted: ``_not_sent`` True

    When ``parse_mode_fallback`` is enabled and Telegram returns an entity parse error,
    we retry once with ``parse_mode`` removed.

    IMPORTANT: httpx responses MUST be closed (``await resp.aclose()``) to avoid
    exhausting the connection pool under sustained traffic / retries.
    """

    tok = str(token or "").strip()
    if not tok:
        biz.fail(
            "❌ Telegram API 调用失败：缺少 token，无法请求该接口。请配置 TG_BOT_TOKEN 后重试。",
            方法=str(method or ""),
            原因="缺少Token",
            reason="missing_token",
        )
        return None

    url = build_telegram_api_url(tok, method)
    client = await get_http_client()
    limiter = get_telegram_limiter()

    # Normalize payloads.
    jp: Dict[str, Any] = dict(json_payload or {})
    dp: Dict[str, Any] = dict(data or {})
    fp: Dict[str, Any] = dict(files or {})

    last_text = ""
    attempts = max(1, int(max_attempts or 1))
    send_once = is_tg_send_method(method)

    for attempt in range(attempts):
        await limiter.wait()
        try:
            # Split connect/read timeouts for better diagnostics.
            # - connect: 建连/TLS 握手
            # - read: 等待响应（包含 Telegram 侧处理时间）
            total_timeout = max(1.0, float(timeout or 20.0))
            connect_timeout = min(max(6.0, min(12.0, total_timeout)), total_timeout)
            req_timeout = httpx.Timeout(
                total_timeout,
                connect=connect_timeout,
                read=total_timeout,
                write=total_timeout,
                pool=connect_timeout,
            )

            # Use the leak-proof wrapper (always closes response).
            status_code, data_any, text_snip = await async_request_with_retry_json(
                client,
                "POST",
                url,
                json=jp if not (fp or dp) else None,
                data=dp if (fp or dp) else None,
                files=fp if (fp or dp) else None,
                timeout=req_timeout,
                max_attempts=1,  # outer loop controls retries
                backoff=backoff,
                retry_statuses=set(),  # outer loop handles 429/5xx with Telegram-aware logic
                log_ctx=log_ctx or f"tg:{method}",
                text_snip_len=500,
            )
            last_text = text_snip or ""

            data_json: Dict[str, Any] = data_any if isinstance(data_any, dict) else {}
            try:
                data_json["_status"] = int(status_code)
            except (ValueError, TypeError, KeyError) as e:
                biz.detail("Telegram 响应状态码设置失败", 状态码=status_code, 错误=type(e).__name__)

            ok = (status_code == 200) and (data_json.get("ok") is True)
            if ok:
                return data_json

            desc = tg_extract_error(data_json, fallback=last_text)

            # Parse-mode fallback (one extra try).
            if parse_mode_fallback and ("parse_mode" in jp or "parse_mode" in dp) and _is_parse_mode_entity_error(desc):
                biz.warn(
                    "⚠️ Telegram 文本格式解析失败：parse_mode 无法解析实体，"
                    "将移除 parse_mode 重试。建议：请检查相关配置与网络连通性，"
                    "并查看日志字段中的原因后重试。"
                    "建议检查模板中的 Markdown/HTML 标记是否闭合，或降低格式复杂度。",
                    方法=str(method or ""),
                    上下文=str(log_ctx or ""),
                    原因="parse_mode 实体错误",
                    reason="parse_mode_entity_error",
                )
                jp2 = dict(jp)
                dp2 = dict(dp)
                jp2.pop("parse_mode", None)
                dp2.pop("parse_mode", None)

                # Disable recursive fallback to avoid loops.
                return await tg_call_json(
                    method,
                    token=tok,
                    json_payload=jp2 if not (fp or dp) else None,
                    data=dp2 if (fp or dp) else None,
                    files=fp if (fp or dp) else None,
                    timeout=timeout,
                    max_attempts=max(1, min(2, attempts)),
                    backoff=backoff,
                    parse_mode_fallback=False,
                    log_ctx=log_ctx or f"tg:{method}",
                )

            # Respect Telegram JSON retry_after when rate limited.
            if status_code == 429 and attempt < (attempts - 1):
                try:
                    ra = float(((data_json or {}).get("parameters") or {}).get("retry_after") or 0)
                except (ValueError, TypeError, KeyError) as e:
                    biz.detail("Telegram retry_after 读取失败", 错误=type(e).__name__)
                    ra = 0.0
                delay = ra if ra > 0 else _compute_backoff(attempt, backoff)
                # Telegram can return retry_after up to ~60s for bursts; honor it.
                delay = min(max(0.0, float(delay)), 60.0)
                biz.warn(
                    "⚠️ Telegram API 被限流：将等待后重试。建议降低发送频率或检查是否有突发批量推送。",
                    方法=str(method or ""),
                    上下文=str(log_ctx or ""),
                    尝试次数=attempt + 1,
                    最大尝试次数=attempts,
                    重试等待秒=round(delay, 2),
                    描述=(desc or "")[:160],
                    原因="限流",
                    reason="tg_rate_limited",
                )
                if delay:
                    await asyncio.sleep(delay)
                continue

            # 发消息类接口遇到 5xx：Telegram 可能已经处理了这条消息，重发可能重复，直接按「送达不明」返回。
            if send_once and status_code >= 500:
                return _delivery_unknown_result(method, log_ctx, status_code=status_code, data_json=data_json, desc=desc)

            # Retry on 5xx.
            if status_code in {500, 502, 503, 504} and attempt < (attempts - 1):
                delay = _compute_backoff(attempt, backoff)
                biz.warn(
                    "⚠️ Telegram 服务器错误：将等待后重试。建议稍后再试或检查 Telegram 服务状态。",
                    方法=str(method or ""),
                    上下文=str(log_ctx or ""),
                    状态码=int(status_code),
                    尝试次数=attempt + 1,
                    最大尝试次数=attempts,
                    延迟秒=round(delay, 2),
                    原因="Telegram 5xx",
                    reason="tg_5xx",
                )
                if delay:
                    await asyncio.sleep(delay)
                continue

            # Not OK and no more retries -> return parsed JSON if any; else minimal dict.
            if data_json:
                return data_json
            return {"ok": False, "description": desc, "_status": status_code}

        except _RETRYABLE_EXC as exc:
            # 发消息类接口只有请求肯定没发出去（TG_NOT_SENT_EXC：没建起连接、请求没写完）才重试；其余读/写阶段失败时请求可能已经到了 Telegram。
            if send_once and not isinstance(exc, TG_NOT_SENT_EXC):
                return _delivery_unknown_result(method, log_ctx, status_code=0, data_json={}, desc=_exc_desc(exc), error=type(exc).__name__)
            if attempt < (attempts - 1):
                delay = _compute_backoff(attempt, backoff)
                biz.warn(
                    "⚠️ Telegram 请求临时失败：发生网络/超时错误，将等待后重试。建议检查网络/代理稳定性，或适当调大 TG API 超时配置。",
                    方法=str(method or ""),
                    上下文=str(log_ctx or ""),
                    错误=type(exc).__name__,
                    错误详情=str(exc)[:200],
                    连接超时秒=round(float(locals().get("connect_timeout") or 0.0), 2) if "connect_timeout" in locals() else None,
                    总超时秒=round(float(locals().get("total_timeout") or 0.0), 2) if "total_timeout" in locals() else None,
                    尝试次数=attempt + 1,
                    最大尝试次数=attempts,
                    延迟秒=round(delay, 2),
                    原因="可重试网络错误",
                    reason="tg_retryable_exc",
                )
                if delay:
                    await asyncio.sleep(delay)
                continue
            # Health-check getMe is non-critical: avoid emitting huge stack traces that confuse users.
            if str(method or "") == "getMe" and str(log_ctx or "").startswith("health:"):
                biz.warn_once(
                    "⚠️ Telegram 健康检查失败：getMe 在多次重试后仍未成功（将显示为未连接/不健康）。建议：检查 TG_BOT_TOKEN/网络/代理设置后重试。"
                    "建议检查网络/代理是否稳定，或适当调大 TG API 超时配置。",
                    方法=str(method or ""),
                    上下文=str(log_ctx or ""),
                    错误=type(exc).__name__,
                    错误详情=str(exc)[:200],
                    连接超时秒=round(float(locals().get("connect_timeout") or 0.0), 2) if "connect_timeout" in locals() else None,
                    总超时秒=round(float(locals().get("total_timeout") or 0.0), 2) if "total_timeout" in locals() else None,
                    原因="健康检查重试耗尽",
                    reason="tg_health_retry_exhausted",
                    key=f"tg_health:{type(exc).__name__}",
                )
                return None

            biz.fail(
                "❌ Telegram 请求失败：在多次重试后仍未成功。建议检查网络/代理是否可用，或调大超时并观察是否为 Telegram 侧临时波动。",
                方法=str(method or ""),
                上下文=str(log_ctx or ""),
                错误=type(exc).__name__,
                错误详情=str(exc)[:200],
                连接超时秒=round(float(locals().get("connect_timeout") or 0.0), 2) if "connect_timeout" in locals() else None,
                总超时秒=round(float(locals().get("total_timeout") or 0.0), 2) if "total_timeout" in locals() else None,
                原因="重试耗尽",
                reason="tg_retry_exhausted",
                exc=exc,
            )
            return _not_sent_result(exc) if send_once else None
        except httpx.HTTPError:
            biz.fail(
                "❌ Telegram 请求失败：httpx 抛出不可恢复错误。建议检查请求参数、网络环境以及依赖库版本。",
                方法=str(method or ""),
                上下文=str(log_ctx or ""),
                原因="httpx 错误",
                reason="tg_httpx_error",
                exc_info=True,
            )
            return None
        except Exception:
            biz.fail(
                "❌ Telegram 请求失败：发生未预期异常。建议查看异常栈定位代码问题，并确认 Telegram API 返回是否符合预期。",
                方法=str(method or ""),
                上下文=str(log_ctx or ""),
                原因="未预期异常",
                reason="tg_unexpected_error",
                exc_info=True,
            )
            return None

    # Should not reach, but be defensive.
    return {"ok": False, "description": tg_extract_error(None, last_text)}
