from __future__ import annotations

from urllib.parse import urlsplit

from core.bool_flags import parse_bool_flag
from core.logging import get_biz_logger
from core.webhook_security import tg_webhook_secret_token
from ports.settings_provider import get_settings
from settings.retries import RetryCategory, get_retry_config
from settings.timeouts import TimeoutCategory, get_timeout

from .telegram_api import tg_call_json

biz = get_biz_logger(__name__)

# 日志消息常量
_LOG_WEBHOOK_DISABLED = "ℹ️ Telegram Webhook 设置已跳过：入站功能已禁用（TG_BOT_INBOUND_ENABLED=false），如需接收消息请启用"

_LOG_WEBHOOK_NO_URL = (
    "⚠️ Telegram Webhook 设置已跳过：未配置 Webhook 地址。请设置 TG_BOT_WEBHOOK_URL 或同时设置 TG_BOT_WEBHOOK_BASE_URL 和 TG_BOT_WEBHOOK_SECRET"
)

_LOG_WEBHOOK_NO_RESPONSE = "❌ Telegram Webhook 设置失败：API 无响应，请检查网络连接和 TG_BOT_TOKEN 是否正确"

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


async def delete_webhook() -> None:
    """Best-effort unregister Telegram webhook when webhook delivery is disabled."""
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


async def ensure_webhook() -> None:
    """Best-effort register Telegram webhook when TG_BOT_MODE=webhook.

    - Never raises.
    - If webhook URL is not configured, logs a warning and returns.
    """
    try:
        s = get_settings()
    except (AttributeError, RuntimeError) as e:
        biz.detail(
            "ℹ️ 获取配置失败：无法读取系统设置。可能原因：配置模块未初始化或环境变量缺失。影响：Webhook 设置将被跳过",
            exc=e,
        )
        return

    try:
        mode = str(getattr(s, "TG_BOT_MODE", "polling") or "polling").strip().lower()
    except (AttributeError, TypeError) as e:
        biz.detail(
            "ℹ️ 获取 TG_BOT_MODE 失败：无法读取机器人运行模式配置。可能原因：配置格式错误或属性不存在。影响：将使用默认的 polling 模式",
            exc=e,
        )
        mode = "polling"

    if mode != "webhook":
        return

    if not parse_bool_flag(getattr(s, "TG_BOT_INBOUND_ENABLED", False), default=False):
        biz.detail(_LOG_WEBHOOK_DISABLED, stage="tg_webhook")
        return

    url = _build_webhook_url()
    if not url:
        biz.warn(_LOG_WEBHOOK_NO_URL, stage="tg_webhook", 原因="missing_webhook_url")
        return

    payload: dict = {"url": url}
    # 入站会校验这个请求头；路径 secret 只在 URL 里，光拿到 URL 伪造不了 update。
    secret_token = tg_webhook_secret_token(getattr(s, "TG_BOT_TOKEN", None), getattr(s, "TG_BOT_WEBHOOK_SECRET", None))
    if secret_token:
        payload["secret_token"] = secret_token
    if parse_bool_flag(getattr(s, "TG_BOT_WEBHOOK_DROP_PENDING_UPDATES", False), default=False):
        payload["drop_pending_updates"] = True

    retry_config = get_retry_config(RetryCategory.TG_API)
    resp = await tg_call_json(
        "setWebhook",
        json_payload=payload,
        timeout=get_timeout(TimeoutCategory.TG_API),
        max_attempts=retry_config.max_retries,
        backoff=retry_config.backoff,
        log_ctx="tg:setWebhook",
    )

    # 路径里带 TG_BOT_WEBHOOK_SECRET，日志只记打码后的地址
    log_url = _mask_webhook_url(url, str(getattr(s, "TG_BOT_WEBHOOK_SECRET", "") or "").strip())
    if not isinstance(resp, dict):
        biz.fail(_LOG_WEBHOOK_NO_RESPONSE, 地址=log_url)
        return

    if resp.get("ok") is True:
        biz.ok(_LOG_WEBHOOK_SUCCESS, 地址=log_url)
        return

    # Best-effort error description
    try:
        desc = str(resp.get("description") or resp.get("error_description") or "").strip()
    except (AttributeError, TypeError) as e:
        biz.detail(
            "ℹ️ 解析 Webhook 错误描述失败：无法从 Telegram 响应中提取错误信息。可能原因：响应格式异常或字段缺失。影响：错误日志可能不包含详细原因",
            exc=e,
        )
        desc = ""

    biz.fail(
        _LOG_WEBHOOK_FAILED.format(desc=desc[:200] if desc else "未知错误"),
        地址=log_url,
        ok=resp.get("ok"),
    )
