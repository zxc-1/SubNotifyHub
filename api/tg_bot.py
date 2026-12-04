from __future__ import annotations

import traceback
from typing import Any, Dict

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.background import BackgroundTask

from api.responses import ErrorCodes, success_response
from application.errors import AppError
from core.bool_flags import parse_bool_flag
from core.exceptions.base import ValidationError as AppValidationError
from core.logging import get_biz_logger, get_trace_id
from core.webhook_security import secret_matches, tg_webhook_secret_token
from ports.settings_provider import get_settings
from tg_bot.app.dispatcher import process_update

biz = get_biz_logger(__name__)

router = APIRouter()


def _update_id_of(payload: Dict[str, Any]) -> int:
    raw = payload.get("update_id")
    # Telegram 发来的 update_id 一定是整数；别的形状记成 0，不影响提示用户
    return raw if isinstance(raw, int) else 0


async def _record_and_notify_failed_update(*, token: str, update: Dict[str, Any], error: str, trace: str) -> None:
    # 用到时再导入：导入 api 模块不连带拉起轮询模块
    from tg_bot.infra.polling import record_failed_update_and_notify

    await record_failed_update_and_notify(token=token, uid=_update_id_of(update), upd=update, error=error, trace=trace)


@router.post("/tg/webhook/{secret}")
async def tg_webhook(secret: str, request: Request) -> JSONResponse:
    """Telegram inbound webhook.

    Note:
      - When polling mode is enabled, webhook is intentionally disabled.
      - On handler failures we default to returning 200 to avoid Telegram retry storms.
    """

    s = get_settings()
    trace_id = get_trace_id()
    remote_ip = getattr(getattr(request, "client", None), "host", None)

    if not parse_bool_flag(getattr(s, "TG_BOT_INBOUND_ENABLED", False), default=False):
        biz.warn(
            "⚠️ Telegram Webhook 已拒绝：入站功能已禁用（TG_BOT_INBOUND_ENABLED=false）。如需接收消息请在配置中启用入站功能。",
            trace_id=trace_id,
            远端IP=remote_ip,
        )
        raise AppError(
            "Telegram bot inbound disabled",
            error_code=ErrorCodes.DISABLED,
            status_code=404,
        )

    if str(getattr(s, "TG_BOT_MODE", "polling") or "polling").strip().lower() == "polling":
        biz.warn(
            "⚠️ Telegram Webhook 已拒绝：当前处于 polling 模式（Webhook 已禁用）。如需启用 Webhook 请将 TG_BOT_MODE 切换为 webhook。",
            trace_id=trace_id,
            远端IP=remote_ip,
        )
        # When polling is enabled, webhook is intentionally disabled.
        raise AppError(
            "Webhook disabled in polling mode",
            error_code=ErrorCodes.DISABLED,
            status_code=404,
        )

    if not secret_matches(secret, s.TG_BOT_WEBHOOK_SECRET):
        # Do not log secret. Keep message generic.
        biz.warn(
            "⚠️ Telegram Webhook 已拒绝：secret 校验失败。建议检查 TG_BOT_WEBHOOK_SECRET 是否与路由参数一致。",
            trace_id=trace_id,
            远端IP=remote_ip,
        )
        raise AppError(
            "Not found",
            error_code=ErrorCodes.NOT_FOUND,
            status_code=404,
        )

    # 路径 secret 对上之后再看 setWebhook 时登记的请求头；没配 TG_BOT_TOKEN 时期望值为空，一律拒绝。
    expected_header = tg_webhook_secret_token(getattr(s, "TG_BOT_TOKEN", None), s.TG_BOT_WEBHOOK_SECRET)
    if not secret_matches(request.headers.get("X-Telegram-Bot-Api-Secret-Token"), expected_header):
        biz.warn(
            "⚠️ Telegram Webhook 已拒绝：缺少或错误的 X-Telegram-Bot-Api-Secret-Token，返回 403。"
            "建议：确认已配置 TG_BOT_TOKEN，然后重新保存 TG 配置或重启服务，让 setWebhook 登记新的 secret_token；"
            "如果 webhook 地址可能泄露，顺便更换 TG_BOT_WEBHOOK_SECRET。",
            trace_id=trace_id,
            远端IP=remote_ip,
            reason="tg_webhook_secret_token_mismatch",
        )
        raise AppError(
            "Forbidden",
            error_code=ErrorCodes.FORBIDDEN,
            status_code=403,
        )

    try:
        payload_raw: Any = await request.json()
    except Exception as e:
        biz.warn(
            "⚠️ Telegram Webhook 请求解析失败：请求体不是合法 JSON。建议检查反向代理/上游是否发送了有效 JSON。",
            trace_id=trace_id,
            远端IP=remote_ip,
            exc=e,
        )
        raise AppValidationError(
            "Invalid JSON body",
            error_code=ErrorCodes.INVALID_JSON,
            status_code=400,
        ) from e
    if not isinstance(payload_raw, dict):
        biz.warn(
            "⚠️ Telegram Webhook 请求解析失败：请求体 JSON 不是对象，无法按 update 处理。建议检查上游是否发送 Telegram update object。",
            trace_id=trace_id,
            远端IP=remote_ip,
            payload_type=type(payload_raw).__name__,
        )
        raise AppValidationError(
            "JSON body must be an object",
            error_code=ErrorCodes.VALIDATION_ERROR,
            status_code=400,
        )
    payload: Dict[str, Any] = payload_raw

    # Fire-and-forget is not allowed here; process inline but be safe.
    try:
        await process_update(payload)
    except Exception as e:
        trace = traceback.format_exc()
        biz.fail(
            "❌ Telegram Webhook 处理失败：process_update 发生未捕获异常，已按配置决定是否返回 200。建议查看 traceback 并用该 update 复现。",
            trace_id=trace_id,
            远端IP=remote_ip,
            exc=e,
        )
        # By default return 200 to avoid Telegram retry storms.
        # If you want Telegram to retry on failures, set TG_BOT_WEBHOOK_RETURN_OK_ON_ERROR=false
        if not parse_bool_flag(getattr(s, "TG_BOT_WEBHOOK_RETURN_OK_ON_ERROR", True), default=True):
            # Telegram 会重投：这时不记失败表、不提示，免得每次重投都刷一条
            raise AppError(
                "Process update failed",
                error_code=ErrorCodes.INTERNAL_ERROR,
                status_code=500,
            ) from e
        response = success_response(data={"processed": False, "acknowledged": True, "error": "process_update_failed"})
        # 和轮询一样写失败表、回用户一句。放到响应之后：Telegram 等响应超时会重投同一个 update
        response.background = BackgroundTask(
            _record_and_notify_failed_update,
            token=str(getattr(s, "TG_BOT_TOKEN", "") or ""),
            update=payload,
            error=f"{type(e).__name__}: {e}",
            trace=trace,
        )
        return response

    biz.ok(
        "✅ Telegram Webhook 处理完成：已成功处理本次 update。无需操作。",
        trace_id=trace_id,
        远端IP=remote_ip,
    )
    return success_response(data={"processed": True})
