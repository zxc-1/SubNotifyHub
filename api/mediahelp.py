from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError as PydanticValidationError

from api.responses import ErrorCodes, success_response
from application.errors import AppError, TemporaryError
from core.exceptions.base import ValidationError as AppValidationError
from core.logging import get_biz_logger, get_trace_id
from core.webhook_security import get_remote_ip, verify_mediahelp_notify
from notifier.mediahelp_notify import MediaHelpNotifyPayload, build_mediahelp_notification
from notifier.worker import NotificationWorker

biz = get_biz_logger(__name__)
router = APIRouter()


@router.post("/notify/mediahelp")
async def notify_mediahelp(
    request: Request,
) -> JSONResponse:
    """Notification entrypoint for MediaHelp/Forward (push into worker queue)."""
    client_host = get_remote_ip(request)
    path = str(request.url.path)

    with biz.entry(
        domain="回调",
        action="MediaHelp 通知",
        group_title="MediaHelp 通知入队",
        远端IP=str(client_host or ""),
        路径=str(path or ""),
        trace_id=str(get_trace_id() or ""),
    ):
        biz.info("ℹ️ 收到 MediaHelp 通知：已接收请求，准备校验鉴权并构建通知内容。")

        # Protected by MEDIAHELP_TOKEN (Authorization / X-MediaHelp-Token / X-Forward-Token / ?token=...).
        try:
            verify_mediahelp_notify(request, None)
        except Exception as e:
            biz.warn(
                "⚠️ MediaHelp 通知已拒绝：鉴权校验失败，当前事件不会入队。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                "建议检查 MEDIAHELP_TOKEN 与请求头/参数是否一致。",
                错误=type(e).__name__,
                reason="mediahelp_auth_failed",
            )
            raise

        try:
            raw_payload: Any = await request.json()
        except Exception as e:
            biz.warn(
                "⚠️ MediaHelp 通知已拒绝：请求体不是合法 JSON，无法解析事件内容。建议检查 Content-Type 与请求体内容。",
                错误=type(e).__name__,
                reason="invalid_json",
            )
            raise AppValidationError(
                "Invalid JSON body",
                error_code=ErrorCodes.INVALID_JSON,
                status_code=400,
            ) from e

        try:
            payload = MediaHelpNotifyPayload.model_validate(raw_payload)
        except PydanticValidationError as e:
            biz.warn(
                "⚠️ MediaHelp 通知已拒绝：请求体结构不符合 MediaHelp 通知格式。建议检查请求体是否为 JSON object。",
                错误=type(e).__name__,
                reason="invalid_payload",
            )
            raise AppValidationError(
                "Invalid MediaHelp payload",
                error_code=ErrorCodes.VALIDATION_ERROR,
                status_code=400,
            ) from e

        # Prefer centralized ctx, fall back to legacy app.state
        worker: Optional[NotificationWorker] = None
        try:
            from api.deps import get_ctx

            worker = getattr(get_ctx(request), "notifier_worker", None)
        except (ImportError, AttributeError, RuntimeError, TemporaryError, AppError) as e:
            biz.warn(
                "⚠️ MediaHelp 上下文获取失败：将使用备用 app.state 获取 Worker（不影响推送）。建议检查依赖注入 get_ctx 是否可用。",
                错误=type(e).__name__,
                reason="mediahelp_ctx_failed",
            )
            worker = getattr(request.app.state, "notifier_worker", None)

        if not worker:
            biz.fail(
                "❌ MediaHelp 入队失败：通知队列未启动，无法处理该事件。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                "建议启动 Notifier Worker 或检查启动日志。",
                reason="worker_not_started",
            )
            raise TemporaryError(
                "Worker not started",
                error_code=ErrorCodes.WORKER_NOT_STARTED,
                status_code=503,
            )

        content = build_mediahelp_notification(payload)
        if content is None:
            biz.info(
                "ℹ️ MediaHelp 通知已忽略：该事件无需处理，不会发送推送。无需操作。",
                事件=str(getattr(payload, "event", "") or "")[:80],
                reason="mediahelp_ignored",
            )
            return success_response(data={"ignored": True})

        res = await worker.enqueue(content)
        if not getattr(res, "ok", False):
            status = str(getattr(res, "status", ""))
            if "queue_full" in status:
                code = ErrorCodes.QUEUE_FULL
                message = "Notification queue is full"
                exc = TemporaryError(message, error_code=code, status_code=503)
                biz.warn(
                    "⚠️ MediaHelp 入队失败：通知队列已满，当前事件无法入队。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                    "建议提高队列容量/并发或排查是否出现消息风暴。",
                    reason="queue_full",
                )
            elif "stopped" in status:
                code = ErrorCodes.WORKER_NOT_STARTED
                message = "Worker stopped"
                exc = TemporaryError(message, error_code=code, status_code=503)
                biz.warn(
                    "⚠️ MediaHelp 入队失败：通知队列已停止，当前事件无法处理。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
                    "建议检查 Worker 是否仍在运行并重启服务。",
                    reason="worker_stopped",
                )
            else:
                code = ErrorCodes.INTERNAL_ERROR
                message = "Enqueue failed"
                exc = AppError(message, error_code=code, status_code=503)
                biz.fail(
                    "❌ MediaHelp 入队失败：内部入队异常，任务未进入队列。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
                    "建议查看错误栈并复现该事件。",
                    reason="enqueue_failed",
                )
            raise exc

        biz.ok(
            "✅ MediaHelp 入队成功：任务已写入通知队列，后续将异步处理并推送 Telegram。无需操作。",
        )
        return success_response(data={"enqueued": True})
