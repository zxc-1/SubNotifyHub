from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, NoReturn, Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from api.deps import get_ctx
from api.responses import ErrorCodes, error_response, success_response
from application.errors import AppError, TemporaryError
from application.usecases.ingest_emby_webhook import ingest_emby_webhook
from core.exceptions.base import ValidationError as AppValidationError
from core.logging import get_biz_logger, get_trace_id
from core.webhook_security import get_remote_ip, secret_matches, verify_emby_webhook
from domain.media_workflows.errors import MediaWorkflowError
from notifier.worker import NotificationWorker
from services.dedup.services.ingest_monitor_hook import schedule_ingest_monitor

biz = get_biz_logger(__name__)
router = APIRouter()


@dataclass(slots=True)
class Cd2WebhookContext:
    request: Request
    payload: dict[str, Any]
    task_id: str
    status: str
    progress: Any
    err: str
    result_paths: Any
    pool: Any
    load_crawler_config: Any = None
    row: dict[str, Any] | None = None
    cfg: Any = None
    normalized_status: str = "unknown"
    progress_int: int | None = None
    terminal: bool = False
    # False：本地任务已是终态，这次回调没有改动任何字段（重复/迟到的回调）。
    applied: bool = True
    title: str = ""
    notify_message: str = ""


def _first_non_none_payload_value(payload: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in payload and payload[key] is not None:
            return payload[key]
    return None


def _verify_emby_request(request: Request) -> None:
    # Validate webhook signature/header (may raise ValidationError/HTTPException)
    try:
        verify_emby_webhook(request)
    except Exception as e:
        biz.warn(
            "⚠️ Emby Webhook 已拒绝：鉴权/签名校验失败，当前请求不会入队。建议检查 Emby Webhook secret 与服务端配置是否一致。",
            错误=type(e).__name__,
            reason="emby_webhook_verify_failed",
        )
        raise


def _require_ctx(request: Request) -> Any:
    # Prefer centralized ctx wiring.
    try:
        return get_ctx(request)
    except Exception as e:
        biz.fail(
            "❌ Emby Webhook 处理失败：应用上下文尚未就绪，无法入队。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
            "建议确认服务已启动完成（依赖已连接）后重试。",
            exc=e,
            reason="context_not_ready",
        )
        raise TemporaryError(
            "Application context not ready",
            error_code=ErrorCodes.CONTEXT_NOT_READY,
            status_code=503,
        ) from e


async def _read_emby_payload(request: Request) -> dict[str, Any]:
    try:
        payload_raw: Any = await request.json()
    except Exception as e:
        biz.warn(
            "⚠️ Emby Webhook 已拒绝：请求体不是合法 JSON，无法解析事件内容。建议检查 Emby Webhook 的 Content-Type 与请求体内容。",
            错误=type(e).__name__,
            reason="invalid_json",
        )
        raise AppValidationError(
            "Invalid JSON body",
            error_code=ErrorCodes.INVALID_JSON,
            status_code=400,
        ) from e
    if not isinstance(payload_raw, dict):
        biz.warn(
            "⚠️ Emby Webhook 已拒绝：请求体 JSON 不是对象，无法读取事件字段。建议检查 Emby Webhook payload 是否为 object。",
            payload_type=type(payload_raw).__name__,
            reason="emby_payload_not_object",
        )
        raise AppValidationError(
            "JSON body must be an object",
            error_code=ErrorCodes.VALIDATION_ERROR,
            status_code=400,
        )
    return payload_raw


async def _route_native_emby(request: Request, payload: dict[str, Any]) -> tuple[JSONResponse | None, Any]:
    """Offer the event to an enabled native media runtime; return (response to send now, notification to enqueue)."""
    runtime = getattr(request.app.state, "media_workflows", None)
    notification = payload
    if runtime is not None and runtime.enabled:
        if not runtime.ready:
            # 启动中或启动失败时读不到原生的 Emby 设置：这次照旧走原来的通知，不让通知跟着丢掉
            biz.warn(
                "⚠️ 原生媒体后端还没就绪：这次 Emby 回调照旧走原来的通知，原生的删除同步和入库记录这次不处理。建议：查看原生媒体后端的启动日志。",
                原因=str(getattr(runtime, "reason", "") or ""),
                reason="native_media_not_ready",
            )
            return None, notification
        try:
            decision = await runtime.emby_servers.webhook(payload, deletions=runtime.emby_deletions, on_known_server=schedule_ingest_monitor)
        except MediaWorkflowError as exc:
            return error_response(exc.code, exc.message, status_code=503 if exc.retryable else 409), notification
        if decision.status != "LEGACY":
            if decision.content is None:
                return success_response(data={"status": decision.status, "job_id": decision.job_id}), notification
            notification = decision.content
    return None, notification


def _raise_enqueue_failure(result: Any) -> NoReturn:
    if result.status == "STOPPED":
        biz.warn(
            "⚠️ Emby Webhook 入队失败：通知队列已停止，当前事件无法处理。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "建议检查 Worker 是否仍在运行并重启服务。",
            条目ID=str(result.item_id or ""),
            条目名称=str(result.item_name or "")[:120],
            reason="worker_stopped",
        )
        raise TemporaryError(
            "Notification worker stopped",
            error_code=ErrorCodes.WORKER_NOT_STARTED,
            status_code=503,
        )
    if result.status == "QUEUE_FULL":
        biz.warn(
            "⚠️ Emby Webhook 入队失败：通知队列已满，暂时无法入队。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "建议提高队列容量/并发或排查是否出现消息风暴。",
            条目ID=str(result.item_id or ""),
            条目名称=str(result.item_name or "")[:120],
            reason="queue_full",
        )
        raise TemporaryError(
            "Notification queue is full",
            error_code=ErrorCodes.QUEUE_FULL,
            status_code=503,
        )

    biz.fail(
        "❌ Emby Webhook 入队失败：内部处理返回异常状态，任务未入队。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
        "建议查看上游 payload/内部错误栈并复现。",
        条目ID=str(result.item_id or ""),
        条目名称=str(result.item_name or "")[:120],
        状态=str(result.status or ""),
        reason="enqueue_failed",
    )
    raise AppError(
        "Enqueue failed",
        error_code=ErrorCodes.INTERNAL_ERROR,
        status_code=500,
    )


@router.post("/emby/webhook")
async def emby_webhook(request: Request) -> JSONResponse:
    """Emby webhook endpoint: validate + enqueue into worker."""
    t0 = time.monotonic()
    client_host = get_remote_ip(request)
    path = str(request.url.path)

    with biz.entry(
        domain="回调",
        action="Emby 回调",
        group_title="Emby 回调处理",
        远端IP=str(client_host or ""),
        路径=str(path or ""),
        trace_id=str(get_trace_id() or ""),
    ):
        biz.info(
            "ℹ️ 收到 Emby 回调：已接收请求，准备校验签名并解析 payload。",
        )

        _verify_emby_request(request)
        ctx = _require_ctx(request)

        # Prefer ctx (centralized state). Allow app.state overrides for tests/runtime hacks.
        worker: Optional[NotificationWorker] = getattr(request.app.state, "notifier_worker", None) or getattr(ctx, "notifier_worker", None)
        deduper = getattr(request.app.state, "deduper", None) or getattr(ctx, "deduper", None)

        payload = await _read_emby_payload(request)
        early, notification = await _route_native_emby(request, payload)
        if early is not None:
            return early
        if not worker:
            raise TemporaryError("Notification worker not started", error_code=ErrorCodes.WORKER_NOT_STARTED, status_code=503)

        biz.info(
            "ℹ️ Emby Webhook 已解析：准备计算去重并写入通知队列。如后续未收到推送请查看入队结果日志。",
        )

        result = await ingest_emby_webhook(
            notification,
            ctx=ctx,
            worker=worker,
            deduper=deduper,
            started_monotonic=t0,
        )

        if result.status == "DUPLICATE":
            biz.info(
                "ℹ️ Emby Webhook 已忽略：检测到重复请求（去重命中），将不再重复入队。无需操作。",
                条目ID=str(result.item_id or ""),
                条目名称=str(result.item_name or "")[:120],
                reason="duplicate_webhook",
            )
            return success_response(data={"status": "DUPLICATE", "item_id": result.item_id})

        if result.status != "ACCEPTED":
            _raise_enqueue_failure(result)

        biz.ok(
            "✅ Emby Webhook 入队成功：任务已写入通知队列，后续将异步处理并推送 Telegram。无需操作。",
            条目ID=str(result.item_id or ""),
            条目名称=str(result.item_name or "")[:120],
        )
        # 新入库事件另交给入库监控在后台判重；不等待、不抛异常，不影响上面的通知入队。
        if notification is payload:
            schedule_ingest_monitor(payload)
        return success_response(data={"status": "ACCEPTED", "item_id": result.item_id or getattr(notification, "item_id", None)})


@router.post("/cd2/task")
async def cd2_task_webhook(request: Request) -> JSONResponse:
    """Task status callback for user scripts (optional).

    CloudDrive2 never calls this itself; task status comes from the background poller. A callback must carry the
    configured secret via header `X-CD2-Token` or query `token`; with no secret configured every call gets 403.
    Payload best-effort supports:
      {task_id|id, status|state, progress, error|message, result_paths}
    """
    client_host = get_remote_ip(request)
    path = str(request.url.path)

    with biz.entry(
        domain="CD2",
        action="回调",
        group_title="CD2 回调处理",
        远端IP=str(client_host or ""),
        路径=str(path or ""),
        trace_id=str(get_trace_id() or ""),
    ):
        biz.info("ℹ️ 收到 CD2 回调：已接收任务状态回调，准备校验鉴权并更新本地任务状态。")
        parsed = await parse_webhook_request(request)
        if isinstance(parsed, JSONResponse):
            return parsed

        loaded = await load_target_task(parsed)
        if isinstance(loaded, JSONResponse):
            return loaded

        await apply_task_transition(parsed)
        await emit_side_effects(parsed)
        return build_webhook_response(parsed)


async def parse_webhook_request(request: Request) -> Cd2WebhookContext | JSONResponse:
    secret = ""
    load_crawler_config = None
    try:
        from crawler.config import load_crawler_config as _load

        load_crawler_config = _load
        cfg0 = _load()
        secret = str(getattr(cfg0, "deliver_cd2_webhook_secret", "") or "").strip()
    except Exception as exc:
        biz.warn(
            "⚠️ CD2 Webhook 配置读取失败：无法加载 crawler 配置，已拒绝本次回调以避免跳过鉴权校验。"
            "建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "建议检查 crawler 配置文件与依赖是否可导入。",
            错误=type(exc).__name__,
            reason="cd2_config_load_failed",
        )
        return error_response(ErrorCodes.CONTEXT_NOT_READY, "crawler_config_not_ready", status_code=503)

    if not secret:
        biz.warn(
            "⚠️ CD2 Webhook 已拒绝：未配置回调 Secret，不接受未鉴权的回调；任务状态仍由后台轮询更新。建议：需要回调时在配置页 CD2 面板设置回调 Secret。",
            reason="cd2_secret_not_configured",
        )
        return error_response(ErrorCodes.FORBIDDEN, "webhook_secret_not_configured", status_code=403)
    token = (request.headers.get("X-CD2-Token") or request.query_params.get("token") or "").strip()
    if not secret_matches(token, secret):
        biz.warn(
            "⚠️ CD2 Webhook 已拒绝：token 校验失败，当前请求不会更新本地任务。建议检查 X-CD2-Token 或 token 参数是否与配置一致。",
            reason="cd2_token_mismatch",
        )
        return error_response(ErrorCodes.FORBIDDEN, "forbidden", status_code=403)

    try:
        payload = await request.json()
    except Exception as exc:
        biz.warn(
            "⚠️ CD2 Webhook 已拒绝：请求体不是合法 JSON，无法解析任务状态。建议检查 CD2 回调的 Content-Type 与请求体内容。",
            错误=type(exc).__name__,
            reason="cd2_invalid_json",
        )
        return error_response(ErrorCodes.INVALID_JSON, "invalid json", status_code=400)

    if not isinstance(payload, dict):
        biz.warn(
            "⚠️ CD2 Webhook 已拒绝：请求体 JSON 不是对象，无法读取任务状态字段。建议检查 CD2 回调 payload 是否为 object。",
            payload_type=type(payload).__name__,
            reason="cd2_payload_not_object",
        )
        return error_response(ErrorCodes.VALIDATION_ERROR, "json_object_required", status_code=400)

    task_id = str(payload.get("task_id") or payload.get("taskId") or payload.get("id") or "").strip()
    if not task_id:
        biz.warn(
            "⚠️ CD2 Webhook 已拒绝：缺少 task_id，无法定位本地任务记录。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。"
            "建议检查 CD2 回调 payload 是否包含 task_id/id 字段。",
            reason="cd2_task_id_missing",
        )
        return error_response(ErrorCodes.VALIDATION_ERROR, "task_id_required", status_code=400)

    pool = getattr(request.app.state, "crawler_db_pool", None)
    if not pool:
        biz.fail(
            "❌ CD2 Webhook 处理失败：crawler_db_pool 未就绪，无法更新本地任务状态。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
            "建议检查 crawler 数据库连接与启动顺序。",
            reason="crawler_db_pool_not_ready",
        )
        return error_response(ErrorCodes.CONTEXT_NOT_READY, "crawler_db_pool_not_ready", status_code=503)

    return Cd2WebhookContext(
        request=request,
        payload=payload,
        task_id=task_id,
        status=str(payload.get("status") or payload.get("state") or payload.get("taskStatus") or "").lower().strip(),
        progress=_first_non_none_payload_value(payload, "progress", "percent", "percentDone"),
        err=str(payload.get("error") or payload.get("message") or payload.get("errorMessage") or "").strip(),
        result_paths=payload.get("result_paths") or payload.get("resultPaths") or payload.get("paths"),
        pool=pool,
        load_crawler_config=load_crawler_config,
    )


async def load_target_task(context: Cd2WebhookContext) -> JSONResponse | None:
    context.row = await context.pool.fetchone_optional(
        """
        SELECT id, article_id, save_path, remote_task_id, notify_success, notify_failed
        FROM crawler.crawler_delivery_tasks
        WHERE deliver_to='cd2' AND remote_task_id=$1
        ORDER BY created_at DESC
        LIMIT 1
        """,
        context.task_id,
    )
    if not context.row:
        biz.info(
            "ℹ️ CD2 Webhook 已忽略：未找到对应的本地任务记录，状态不会更新。无需操作。",
            远端任务ID=context.task_id,
            reason="local_task_not_found",
        )
        return success_response(data={"status": "IGNORED", "reason": "local_task_not_found"})

    try:
        context.cfg = context.load_crawler_config() if context.load_crawler_config is not None else None
    except Exception as exc:
        biz.warn(
            "⚠️ crawler 配置读取失败：将以无通知配置继续更新状态。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。建议检查 crawler 配置文件。",
            错误=type(exc).__name__,
            reason="crawler_config_reload_failed",
        )
        context.cfg = None
    return None


def _normalize_cd2_status(status: str) -> str:
    status = (status or "").lower()
    if status in ("success", "succeed", "done", "finished", "complete", "completed"):
        return "success"
    if status in ("failed", "fail", "error", "aborted", "abort", "cancelled", "canceled"):
        return "failed"
    if status in ("running", "downloading"):
        return "running"
    if status in ("pending", "waiting", "queued", "queue", "created"):
        return "pending"
    return "unknown"


def _parse_cd2_progress(progress: Any) -> int | None:
    try:
        return int(float(progress)) if progress is not None else None
    except Exception:
        biz.info(
            "ℹ️ CD2 Webhook 进度解析失败：progress 不是数字，已忽略进度字段。无需操作。",
            progress=str(progress)[:80],
            reason="cd2_progress_parse_failed",
        )
        return None


async def apply_task_transition(context: Cd2WebhookContext) -> None:
    from crawler.queue.delivery import cd2_update_poll_result

    context.normalized_status = _normalize_cd2_status(context.status)
    context.progress_int = _parse_cd2_progress(context.progress)
    context.terminal = context.normalized_status in ("success", "failed")

    try:
        context.applied = await cd2_update_poll_result(
            context.pool,
            task_id=str((context.row or {}).get("id")),
            remote_status=context.normalized_status,
            remote_progress=context.progress_int,
            remote_error_msg=context.err[:500] if context.err else None,
            result_paths=context.result_paths,
            terminal=context.terminal,
        )
    except Exception as exc:
        biz.fail(
            "❌ CD2 Webhook 更新失败：写入本地任务状态时发生异常。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
            "建议检查数据库连接与表结构是否一致。",
            exc=exc,
            远端任务ID=context.task_id,
            reason="cd2_update_failed",
        )
        raise


async def _load_cd2_title(context: Cd2WebhookContext) -> str:
    try:
        article_id = (context.row or {}).get("article_id")
        if article_id is not None:
            row = await context.pool.fetchone_optional("SELECT title FROM public.article WHERE id=$1", int(article_id))
            return str((row or {}).get("title") or "").strip()
    except Exception as exc:
        biz.warn(
            "⚠️ CD2 Webhook 标题补全失败：无法读取文章标题，将使用空标题继续通知。建议：请检查相关配置与网络连通性，并查看日志字段中的原因后重试。无需操作。",
            错误=type(exc).__name__,
            reason="cd2_title_fetch_failed",
        )
    return ""


def _build_cd2_notify_message(context: Cd2WebhookContext) -> str:
    if context.normalized_status == "success":
        return f"✅ CD2 下载完成\n\n🧩 {context.title or ''}\n🆔 {context.task_id}\n📁 {(context.row or {}).get('save_path', '')}"
    return f"🧨 CD2 下载失败\n\n🧩 {context.title or ''}\n🆔 {context.task_id}\n📁 {(context.row or {}).get('save_path', '')}\n💥 {context.err[:200]}"


async def emit_side_effects(context: Cd2WebhookContext) -> None:
    if not context.applied:
        biz.info(
            "ℹ️ CD2 回调已忽略：本地任务已是终态（完成或失败），重复或迟到的回调不会改写状态，也不会再发通知。无需操作。",
            远端任务ID=context.task_id,
            回调状态=context.normalized_status,
            reason="already_terminal",
        )
        return
    if not context.terminal:
        biz.info(
            "ℹ️ CD2 任务状态已更新：任务仍在进行中。无需操作。",
            远端任务ID=context.task_id,
            状态=context.normalized_status,
        )
        return

    from crawler.delivery_notify import try_notify_delivery

    context.title = await _load_cd2_title(context)
    if context.normalized_status == "success":
        biz.ok(
            "✅ CD2 下载完成：本地任务状态已更新并将发送完成通知。无需操作。",
            远端任务ID=context.task_id,
            条目ID=str((context.row or {}).get("article_id") or ""),
        )
    else:
        biz.fail(
            "❌ CD2 下载失败：远端任务标记为失败，本地状态已更新并将发送失败通知。建议：请查看错误堆栈与日志字段中的关键参数，修复后重试或回滚变更。"
            "建议查看错误信息并检查下载源/网络。",
            远端任务ID=context.task_id,
            条目ID=str((context.row or {}).get("article_id") or ""),
            错误=(context.err[:200] if context.err else ""),
            reason="cd2_task_failed",
        )

    context.notify_message = _build_cd2_notify_message(context)
    await try_notify_delivery(
        context.pool,
        cfg=context.cfg,
        task=context.row,
        terminal_status=context.normalized_status,
        message=context.notify_message,
        biz=biz,
    )


def build_webhook_response(context: Cd2WebhookContext) -> JSONResponse:
    if not context.applied:
        return success_response(data={"status": "IGNORED", "reason": "already_terminal"})
    return success_response(
        data={
            "status": "UPDATED",
            "remote_status": context.normalized_status,
            "terminal": context.terminal,
        }
    )
