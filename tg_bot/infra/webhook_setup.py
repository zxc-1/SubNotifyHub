from __future__ import annotations

import asyncio
import time
from typing import NamedTuple, Optional
from urllib.parse import urlsplit

from core.bool_flags import parse_bool_flag
from core.exceptions.base import ConfigurationError
from core.logging import get_biz_logger
from core.task_registry import create_task_logged
from core.webhook_security import tg_webhook_secret_token
from ports.settings_provider import get_settings
from ports.task_registry import get_task_registry_optional
from settings.retries import RetryCategory, get_retry_config
from settings.timeouts import TimeoutCategory, get_timeout

from .telegram_api import tg_call_json

biz = get_biz_logger(__name__)

# 启动或保存配置时 setWebhook 暂时失败（连不上、429、5xx）就在后台重试：10 秒起翻倍，封顶 5 分钟。
# 没登记上之前机器人可能收不到消息（比如旧登记的 secret_token 对不上，入站一律 403），不能等用户重存配置或重启。
_RETRY_FIRST_DELAY_SEC = 10.0
_RETRY_MAX_DELAY_SEC = 300.0
_retry_task: Optional[asyncio.Task] = None

# 测试换成假时钟
_now = time.time
_sleep = asyncio.sleep

# 日志消息常量
_LOG_WEBHOOK_DISABLED = "ℹ️ Telegram Webhook 设置已跳过：入站功能已禁用（TG_BOT_INBOUND_ENABLED=false），如需接收消息请启用"

_LOG_WEBHOOK_NO_URL = (
    "⚠️ Telegram Webhook 设置已跳过：未配置 Webhook 地址。请设置 TG_BOT_WEBHOOK_URL 或同时设置 TG_BOT_WEBHOOK_BASE_URL 和 TG_BOT_WEBHOOK_SECRET"
)

_LOG_WEBHOOK_RETRY = (
    "⚠️ Telegram Webhook 暂时没登记上：{reason}。第 {failures} 次失败，将在 {delay:g} 秒后（{next_at}）自动重试，登记成功前机器人可能收不到消息。"
    "建议：检查本机到 api.telegram.org 的网络/代理和 TG_BOT_TOKEN"
)

# 没配 token 时 setWebhook 必然失败，重试也没用：只记一条说明，不排后台重试（以前每 5 分钟一条告警）
_LOG_WEBHOOK_NO_TOKEN = (
    "ℹ️ Telegram Webhook 没登记上：没配 TG_BOT_TOKEN，不自动重试 webhook 登记。建议：配好 TG_BOT_TOKEN 后重新保存 TG 配置（保存时会重新登记）"
)

_LOG_WEBHOOK_RETRY_UNAVAILABLE = (
    "⚠️ Telegram Webhook 暂时没登记上：{reason}。没能安排后台重试（服务可能正在退出），不再自动重试。建议：服务正常运行后重新保存 TG 配置或重启服务"
)

_LOG_WEBHOOK_SUCCESS = "✅ Telegram Webhook 设置成功，Telegram 服务器将把消息推送到此地址"

_LOG_WEBHOOK_FAILED = "❌ Telegram Webhook 设置失败：{desc}。请检查 Webhook 地址是否可从公网访问、SSL 证书是否有效"

_LOG_WEBHOOK_DELETE_SUCCESS = "✅ Telegram Webhook 已清理，Telegram 将不再向本地 Webhook 入口推送更新"

_LOG_WEBHOOK_DELETE_FAILED = "⚠️ Telegram Webhook 清理失败：{desc}。建议检查 Telegram API 连通性后重新保存配置"


def _build_webhook_url() -> str:
    """Build webhook URL from settings.

    Priority:
      1) TG_BOT_WEBHOOK_URL (full URL)
      2) TG_BOT_WEBHOOK_BASE_URL + TG_BOT_WEBHOOK_SECRET

    Returns an empty string if it cannot be built.
    """
    s = get_settings()

    # Prefer explicit full URL
    url = str(getattr(s, "TG_BOT_WEBHOOK_URL", "") or "").strip()
    if url:
        return url

    base = str(getattr(s, "TG_BOT_WEBHOOK_BASE_URL", "") or "").strip()
    secret = str(getattr(s, "TG_BOT_WEBHOOK_SECRET", "") or "").strip()
    if not base or not secret:
        return ""

    base = base.rstrip("/")
    return f"{base}/tg/webhook/{secret}"


_MASK = "<hidden>"


def _mask_webhook_url(url: str, secret: str) -> str:
    """日志用的 Webhook 地址：只留协议、主机和路径前缀。

    secret 在路由 /tg/webhook/{secret} 的最后一段，所以末段一律打码；
    显式配置的完整 URL 可能把 secret 放在别处，与 TG_BOT_WEBHOOK_SECRET 相同的段也打码。
    userinfo、查询串和 fragment 直接丢弃。
    """
    try:
        parts = urlsplit(url)
    except ValueError:
        return _MASK
    host = parts.netloc.rpartition("@")[2]
    segments = parts.path.split("/")
    if segments[-1]:
        segments[-1] = _MASK
    segments = [_MASK if secret and seg == secret else seg for seg in segments]
    prefix = f"{parts.scheme}://{host}" if parts.scheme else host
    return prefix + "/".join(segments)


def _cancel_pending_retry() -> None:
    """新的登记/清理请求一来，排着的重试就作废：否则改回 polling 之后，它还可能把 webhook 又登记回去。"""
    global _retry_task
    task, _retry_task = _retry_task, None
    if task is not None and not task.done():
        task.cancel()


async def delete_webhook() -> None:
    """Best-effort unregister Telegram webhook when webhook delivery is disabled."""
    _cancel_pending_retry()
    try:
        s = get_settings()
    except (AttributeError, RuntimeError) as e:
        biz.detail(
            "ℹ️ 获取配置失败：无法读取系统设置。可能原因：配置模块未初始化或环境变量缺失。影响：Webhook 清理将被跳过",
            exc=e,
        )
        return

    payload: dict = {}
    if parse_bool_flag(getattr(s, "TG_BOT_WEBHOOK_DROP_PENDING_UPDATES", False), default=False):
        payload["drop_pending_updates"] = True

    retry_config = get_retry_config(RetryCategory.TG_API)
    resp = await tg_call_json(
        "deleteWebhook",
        json_payload=payload,
        timeout=get_timeout(TimeoutCategory.TG_API),
        max_attempts=retry_config.max_retries,
        backoff=retry_config.backoff,
        log_ctx="tg:deleteWebhook",
    )

    if isinstance(resp, dict) and resp.get("ok") is True:
        biz.ok(_LOG_WEBHOOK_DELETE_SUCCESS, stage="tg_webhook")
        return

    desc = ""
    try:
        if isinstance(resp, dict):
            desc = str(resp.get("description") or resp.get("error_description") or "").strip()
    except (AttributeError, TypeError) as e:
        biz.detail(
            "ℹ️ 解析 Webhook 清理错误描述失败：无法从 Telegram 响应中提取错误信息。影响：错误日志可能不包含详细原因",
            exc=e,
        )
    biz.warn(_LOG_WEBHOOK_DELETE_FAILED.format(desc=desc[:200] if desc else "未知错误"), stage="tg_webhook")


class _RetryableFailure(NamedTuple):
    reason: str
    log_url: str


def _resp_desc(resp: dict) -> str:
    try:
        return str(resp.get("description") or resp.get("error_description") or "").strip()
    except (AttributeError, TypeError) as e:
        biz.detail(
            "ℹ️ 解析 Webhook 错误描述失败：无法从 Telegram 响应中提取错误信息。可能原因：响应格式异常或字段缺失。影响：错误日志可能不包含详细原因",
            exc=e,
        )
        return ""


def _resp_status(resp: dict) -> int:
    for key in ("_status", "error_code"):
        value = resp.get(key)
        if isinstance(value, int):
            return value
    return 0


def _retryable_reason(resp: dict) -> Optional[str]:
    """Telegram 暂时不可用（429、5xx）时返回原因；其余 4xx 是配置问题（地址不对、token 失效），重试也没用，返回 None。"""
    status = _resp_status(resp)
    if status != 429 and status < 500:
        return None
    desc = _resp_desc(resp)
    return f"Telegram 返回 {status}：{desc[:200]}" if desc else f"Telegram 返回 {status}"


def _webhook_request() -> Optional[tuple[dict, str]]:
    """按当前配置拼 setWebhook 参数和打码后的日志地址；不需要登记（非 webhook 模式、入站关闭、没配地址）时返回 None。"""
    try:
        s = get_settings()
    except (AttributeError, RuntimeError) as e:
        biz.detail(
            "ℹ️ 获取配置失败：无法读取系统设置。可能原因：配置模块未初始化或环境变量缺失。影响：Webhook 设置将被跳过",
            exc=e,
        )
        return None

    try:
        mode = str(getattr(s, "TG_BOT_MODE", "polling") or "polling").strip().lower()
    except (AttributeError, TypeError) as e:
        biz.detail(
            "ℹ️ 获取 TG_BOT_MODE 失败：无法读取机器人运行模式配置。可能原因：配置格式错误或属性不存在。影响：将使用默认的 polling 模式",
            exc=e,
        )
        mode = "polling"

    if mode != "webhook":
        return None

    if not parse_bool_flag(getattr(s, "TG_BOT_INBOUND_ENABLED", False), default=False):
        biz.detail(_LOG_WEBHOOK_DISABLED, stage="tg_webhook")
        return None

    url = _build_webhook_url()
    if not url:
        biz.warn(_LOG_WEBHOOK_NO_URL, stage="tg_webhook", 原因="missing_webhook_url")
        return None

    payload: dict = {"url": url}
    # 入站会校验这个请求头；路径 secret 只在 URL 里，光拿到 URL 伪造不了 update。
    secret_token = tg_webhook_secret_token(getattr(s, "TG_BOT_TOKEN", None), getattr(s, "TG_BOT_WEBHOOK_SECRET", None))
    if secret_token:
        payload["secret_token"] = secret_token
    if parse_bool_flag(getattr(s, "TG_BOT_WEBHOOK_DROP_PENDING_UPDATES", False), default=False):
        payload["drop_pending_updates"] = True

    # 路径里带 TG_BOT_WEBHOOK_SECRET，日志只记打码后的地址
    return payload, _mask_webhook_url(url, str(getattr(s, "TG_BOT_WEBHOOK_SECRET", "") or "").strip())


async def _register_webhook_once() -> Optional[_RetryableFailure]:
    """按当前配置调一次 setWebhook。Telegram 暂时不可用时返回失败原因，由调用方安排重试；其余结果在这里记完日志。"""
    request = _webhook_request()
    if request is None:
        return None
    payload, log_url = request

    retry_config = get_retry_config(RetryCategory.TG_API)
    resp = await tg_call_json(
        "setWebhook",
        json_payload=payload,
        timeout=get_timeout(TimeoutCategory.TG_API),
        max_attempts=retry_config.max_retries,
        backoff=retry_config.backoff,
        log_ctx="tg:setWebhook",
    )

    if not isinstance(resp, dict):
        return _RetryableFailure("Telegram API 无响应（网络不通或超时）", log_url)

    if resp.get("ok") is True:
        biz.ok(_LOG_WEBHOOK_SUCCESS, 地址=log_url)
        return None

    reason = _retryable_reason(resp)
    if reason is not None:
        return _RetryableFailure(reason, log_url)

    desc = _resp_desc(resp)
    biz.fail(
        _LOG_WEBHOOK_FAILED.format(desc=desc[:200] if desc else "未知错误"),
        地址=log_url,
        ok=resp.get("ok"),
    )
    return None


def _retry_delay(failures: int) -> float:
    return min(_RETRY_MAX_DELAY_SEC, _RETRY_FIRST_DELAY_SEC * 2 ** min(failures - 1, 16))


def _warn_retry(failure: _RetryableFailure, *, failures: int, delay: float) -> None:
    next_at = time.strftime("%H:%M:%S", time.localtime(_now() + delay))
    # 用 原因= 而不是 reason=：同一 reason 的告警 30 秒内会被节流，每次失败都要留一条
    biz.warn(
        _LOG_WEBHOOK_RETRY.format(reason=failure.reason, failures=failures, delay=delay, next_at=next_at),
        stage="tg_webhook",
        地址=failure.log_url,
        原因="webhook_register_retry",
    )


def _has_token() -> bool:
    try:
        return bool(str(getattr(get_settings(), "TG_BOT_TOKEN", "") or "").strip())
    except (AttributeError, RuntimeError) as e:
        biz.detail("ℹ️ 读取 TG_BOT_TOKEN 失败：按没配 token 处理，不安排 webhook 登记重试。", exc=e)
        return False


def _note_no_token(failure: _RetryableFailure) -> None:
    biz.info(_LOG_WEBHOOK_NO_TOKEN, stage="tg_webhook", 地址=failure.log_url, 原因="webhook_register_no_token")


async def _retry_loop(failures: int, delay: float) -> None:
    """后台重试，直到登记成功、Telegram 明确拒绝、token 被删掉，或者配置已经不需要 webhook 了。每次都按当时的配置重新拼参数。"""
    while True:
        await _sleep(delay)
        failure = await _register_webhook_once()
        if failure is None:
            return
        if not _has_token():
            _note_no_token(failure)
            return
        failures += 1
        delay = _retry_delay(failures)
        _warn_retry(failure, failures=failures, delay=delay)


async def _start_retry_loop(failure: _RetryableFailure) -> None:
    global _retry_task
    if not _has_token():
        _note_no_token(failure)
        return
    delay = _retry_delay(1)
    coro = _retry_loop(1, delay)
    name = "tg_webhook_register_retry"
    reg = get_task_registry_optional()
    try:
        # 交给 task_registry：服务退出时统一取消，不留悬挂任务
        if reg is not None:
            task = await reg.create_task(coro, name=name)
        else:
            task = create_task_logged(coro, name=name, log=biz)
    except (ConfigurationError, RuntimeError) as e:
        coro.close()
        biz.warn(
            _LOG_WEBHOOK_RETRY_UNAVAILABLE.format(reason=failure.reason),
            stage="tg_webhook",
            地址=failure.log_url,
            原因="webhook_register_retry_unavailable",
            错误=type(e).__name__,
        )
        return
    # 两次登记并发时，只留最后安排的那个重试循环
    _cancel_pending_retry()
    _retry_task = task
    _warn_retry(failure, failures=1, delay=delay)


async def ensure_webhook() -> None:
    """Best-effort register Telegram webhook when TG_BOT_MODE=webhook.

    - Never raises.
    - If webhook URL is not configured, logs a warning and returns.
    - If Telegram is temporarily unavailable (no response, 429, 5xx), keeps retrying in the
      background (10s, doubling, capped at 5 min) until it succeeds. The next ensure/delete call
      supersedes the pending retry; app shutdown cancels it via the task registry.
    - Without TG_BOT_TOKEN the one attempt cannot succeed: logs a single note, no background retry.
    """
    _cancel_pending_retry()
    failure = await _register_webhook_once()
    if failure is not None:
        await _start_retry_loop(failure)
