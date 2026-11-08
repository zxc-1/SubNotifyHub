from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse

from api.responses import error_response, success_response
from integrations.netdisk_connections.crypto import CredentialDecryptError, CredentialEncryptError, CredentialKeyMissingError, CredentialKeyringError
from services.netdisk_rapid.api_schemas import (
    RapidMediaInfoView,
    RapidMediaResolveRequest,
    RapidShareListRequest,
    RapidShareSelectionRequest,
    RapidSourceConfigureRequest,
    RapidSourceLoginStartRequest,
    RapidTaskCreateRequest,
)
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.media_enrichment import resolve_media_infos
from services.netdisk_rapid.models import TaskStatus
from services.netdisk_rapid.options import RapidBatchOptions
from services.netdisk_rapid.sanitization import redact_sensitive_text
from services.netdisk_rapid.task_store import TASK_LIST_ORDERS
from settings.runtime import get_settings

from .routes_base import get_admin_user

router = APIRouter(prefix="/api/netdisk-rapid", dependencies=[Depends(get_admin_user)])


def _is_enabled(request: Request) -> bool:
    settings = getattr(request.app.state, "settings", None)
    if settings is None:
        settings = get_settings()
    return bool(getattr(settings, "NETDISK_RAPID_ENABLED", True))


def _facade(request: Request):
    runtime = getattr(request.app.state, "netdisk_rapid", None)
    facade = getattr(runtime, "facade", None)
    if facade is None:
        raise NetdiskRapidError("NETDISK_RAPID_RUNTIME_UNAVAILABLE", "netdisk rapid runtime is not initialized")
    return facade


def _data(value: Any) -> Any:
    encoded = jsonable_encoder(value)
    return _redact(encoded)


def _redact(value: Any) -> Any:
    if isinstance(value, str):
        return redact_sensitive_text(value)
    if isinstance(value, list):
        return [_redact(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _redact(item) for key, item in value.items()}
    return value


def _error(exc: NetdiskRapidError, *, status_code: int = 400):
    if exc.code in {"OPENLIST_RETIRED", "TARGET_TYPE_RETIRED"}:
        status_code = 410
    return error_response(exc.code, redact_sensitive_text(exc.message), status_code=status_code)


def _credential_error(exc: RuntimeError):
    code = "CREDENTIAL_KEY_MISSING" if isinstance(exc, CredentialKeyMissingError) else "CREDENTIAL_DECRYPT_FAILED"
    return error_response(code, "source credential encryption material is unavailable", status_code=503)


@router.get("/capabilities")
async def get_capabilities(request: Request, refresh: bool = False):
    try:
        value = await _facade(request).capability_gateway.get_capabilities(refresh=refresh)
        return success_response(_data(value))
    except NetdiskRapidError as exc:
        return _error(exc)
    except (CredentialKeyringError, CredentialDecryptError, CredentialEncryptError) as exc:
        return _credential_error(exc)


@router.post("/capabilities/probe")
async def probe_openlist_capabilities(request: Request):
    del request
    return error_response("OPENLIST_RETIRED", "OpenList capability probing is retired", status_code=410)


def _credentials(request: Request):
    runtime = getattr(request.app.state, "netdisk_rapid", None)
    credentials = getattr(runtime, "credentials", None)
    if credentials is None:
        raise NetdiskRapidError("NETDISK_RAPID_RUNTIME_UNAVAILABLE", "Python Rapid runtime is unavailable")
    return credentials


@router.get("/sources")
async def list_sources(request: Request):
    try:
        return success_response(_data({"items": await _credentials(request).public_sources()}))
    except NetdiskRapidError as exc:
        return _error(exc)


@router.put("/sources/{provider_id}")
async def configure_source(request: Request, provider_id: str, payload: RapidSourceConfigureRequest):
    try:
        result = await _credentials(request).configure_source(provider_id, payload.values)
        return success_response(_data(result))
    except NetdiskRapidError as exc:
        return _error(exc)
    except (CredentialKeyringError, CredentialDecryptError, CredentialEncryptError) as exc:
        return _credential_error(exc)


# 来源扫码登录：二维码在服务端生成，凭据由服务端直接写入，浏览器只看到状态。
_LOGIN_STATUS_CODES = {
    "LOGIN_SESSION_NOT_FOUND": 404,
    "LOGIN_QR_RENDER_UNAVAILABLE": 503,
    "NATIVE_PROVIDER_UNAVAILABLE": 502,
    "NATIVE_PROVIDER_UPSTREAM_FAILED": 502,
    "NATIVE_PROVIDER_RESPONSE_INVALID": 502,
    "NATIVE_PROVIDER_RATE_LIMITED": 429,
}


def _login(request: Request):
    runtime = getattr(request.app.state, "netdisk_rapid", None)
    login = getattr(runtime, "login", None)
    if login is None:
        raise NetdiskRapidError("NETDISK_RAPID_RUNTIME_UNAVAILABLE", "Python Rapid runtime is unavailable")
    return login


def _login_view(view: dict[str, Any]) -> dict[str, Any]:
    # qr_image 是自己生成的 data URI，不过脱敏正则；其余字段照常脱敏。
    image = view.get("qr_image")
    data = _data({key: value for key, value in view.items() if key != "qr_image"})
    if image is not None:
        data["qr_image"] = image
    return data


def _login_error(exc: NetdiskRapidError):
    return _error(exc, status_code=_LOGIN_STATUS_CODES.get(exc.code, 400))


@router.post("/login-sessions")
async def start_source_login(request: Request, payload: RapidSourceLoginStartRequest):
    try:
        return success_response(_login_view(await _login(request).start(payload.provider_id, payload.method)))
    except NetdiskRapidError as exc:
        return _login_error(exc)


@router.get("/login-sessions/{session_id}")
async def poll_source_login(request: Request, session_id: str):
    try:
        return success_response(_login_view(await _login(request).poll(session_id)))
    except NetdiskRapidError as exc:
        return _login_error(exc)


@router.delete("/login-sessions/{session_id}")
async def cancel_source_login(request: Request, session_id: str):
    try:
        await _login(request).cancel(session_id)
        return success_response({"session_id": session_id, "cancelled": True})
    except NetdiskRapidError as exc:
        return _login_error(exc)


@router.post("/shares/list")
async def list_share(request: Request, payload: RapidShareListRequest):
    try:
        listing = await _facade(request).probe_share(raw_url=payload.raw_url, password=payload.password, cid=payload.cid)
        return success_response(_data(listing))
    except NetdiskRapidError as exc:
        return _error(exc)
    except (CredentialKeyringError, CredentialDecryptError, CredentialEncryptError) as exc:
        return _credential_error(exc)


@router.post("/shares/selection")
async def submit_selection(request: Request, payload: RapidShareSelectionRequest):
    try:
        if payload.target_type != "115_normal":
            return error_response("TARGET_TYPE_RETIRED", "Rapid supports the 115 Cookie target", status_code=410)
        facade = _facade(request)
        if payload.directory:
            receipt = await facade.submit_directory(
                raw_url=payload.raw_url,
                password=payload.password,
                entry_ref=payload.refs[0],
                target_cid=payload.target_cid,
                target_type="115_normal",
                options=RapidBatchOptions(recursive=True),
            )
        else:
            receipt = await facade.submit_selection(
                raw_url=payload.raw_url,
                password=payload.password,
                refs=payload.refs,
                target_cid=payload.target_cid,
                target_type="115_normal",
            )
        return success_response(_data(receipt), status_code=202)
    except NetdiskRapidError as exc:
        return _error(exc)
    except (CredentialKeyringError, CredentialDecryptError, CredentialEncryptError) as exc:
        return _credential_error(exc)


@router.post("/tasks")
async def submit_task(request: Request, payload: RapidTaskCreateRequest):
    if not _is_enabled(request):
        return error_response("NETDISK_RAPID_DISABLED", "netdisk rapid is disabled", status_code=400)
    if payload.target_type != "115_normal" or any(item.target_type != "115_normal" for item in payload.targets or []):
        return error_response("TARGET_TYPE_RETIRED", "Rapid supports the 115 Cookie target", status_code=410)
    if payload.source_type not in {"share_url", "provider_share_entry", "provider_share_directory"}:
        return error_response("OPENLIST_RETIRED", "legacy OpenList execution is retired", status_code=410)
    try:
        facade = _facade(request)
        if payload.targets is not None:
            if not payload.targets:
                raise NetdiskRapidError("RAPID_TARGETS_REQUIRED", "multi-target submit needs at least one target")
            raise NetdiskRapidError("RAPID_MULTI_TARGET_SOURCE_UNSUPPORTED", "native Rapid supports one 115 Cookie target per submission")
        if payload.source_type == "share_url":
            receipt = await facade.submit_share(
                raw_url=str(payload.raw_url),
                password=payload.password,
                target_cid=payload.target_cid,
                target_type=payload.target_type,
            )
        elif payload.source_type == "provider_share_entry":
            receipts = await facade.submit_selection(
                raw_url=str(payload.raw_url),
                password=payload.password,
                refs=[str(payload.entry_ref)],
                target_cid=payload.target_cid,
                target_type=payload.target_type,
            )
            receipt = receipts[0]
        else:
            receipt = await facade.submit_directory(
                raw_url=str(payload.raw_url),
                password=payload.password,
                entry_ref=str(payload.entry_ref),
                target_cid=payload.target_cid,
                target_type=payload.target_type,
                options=payload.rapid_batch_options(),
            )
        return success_response(_data(receipt), status_code=202)
    except NetdiskRapidError as exc:
        return _error(exc)


def _task_status_filter(raw: str | None) -> str | tuple[str, ...] | None:
    """status 支持单值或逗号分隔多值（任一匹配即命中）；单值仍按原样透传，保持既有调用方语义。"""
    if raw is None:
        return None
    values = tuple(dict.fromkeys(raw.split(",")))
    if any(value not in _TASK_STATUS_VALUES for value in values):
        raise NetdiskRapidError("VALIDATION_ERROR", f"unknown task status: {raw}")
    return values[0] if len(values) == 1 else values


_TASK_SEARCH_MAX_CHARS = 100


def _task_search(raw: str | None) -> str | None:
    """q 按名字（source_path 子串）搜索；首尾空白去掉后为空视为不搜索。"""
    text = (raw or "").strip()
    if len(text) > _TASK_SEARCH_MAX_CHARS:
        raise NetdiskRapidError("VALIDATION_ERROR", f"task search is longer than {_TASK_SEARCH_MAX_CHARS} characters")
    return text or None


@router.get("/tasks")
async def list_tasks(request: Request, limit: int = 50, cursor: str | None = None, status: str | None = None, order: str = "asc", q: str | None = None):
    if order not in TASK_LIST_ORDERS:
        return error_response("VALIDATION_ERROR", f"unknown task list order: {order}", status_code=400)
    try:
        status_filter = _task_status_filter(status)
        search = _task_search(q)
        facade = _facade(request)
        page_kwargs = {"q": search} if search else {}
        items, next_cursor = await facade.list_task_page(limit=max(1, min(limit, 100)), cursor=cursor, status=status_filter, order=order, **page_kwargs)
        # status_counts 不受 status/cursor/limit 影响，前端切筛选时计数不塌；搜索时只数名字命中的任务。
        status_counts = await facade.count_tasks_by_status(**page_kwargs)
        return success_response(_data({"items": list(items), "next_cursor": next_cursor, "status_counts": status_counts}))
    except NetdiskRapidError as exc:
        return _error(exc)


# ============ SSE 实时推送 ============

TERMINAL_STATES = {"success", "failed", "skipped", "cancelled", "cleaned"}

# 合法 task status 值集合，用于 list 查询参数校验（非法值返回 VALIDATION_ERROR 而非静默空集）。
_TASK_STATUS_VALUES = frozenset(status.value for status in TaskStatus)


@router.get("/tasks/stream")
async def stream_tasks(request: Request):
    """SSE 端点：推送运行中任务的状态更新"""

    async def _event_generator():
        try:
            try:
                facade = _facade(request)
            except NetdiskRapidError as exc:
                # runtime 未就绪：发一次性 error 事件优雅降级，避免 EventSource 直接连接失败。
                payload = {"code": exc.code, "message": redact_sensitive_text(exc.message)}
                yield f"event: error\ndata: {json.dumps(payload)}\n\n"
                return
            while True:
                # 检查客户端是否断开
                if await request.is_disconnected():
                    break

                # 拉取最近任务（limit=50 与前端 DEFAULT_LIMIT 一致）
                try:
                    items, _ = await facade.list_task_page(limit=50, status=None)
                    running = [t for t in items if t.status not in TERMINAL_STATES]

                    if running:
                        # 推送运行中任务
                        data = _data(running)
                        yield f"event: task_update\ndata: {json.dumps(data)}\n\n"
                    else:
                        # 无运行中任务时发送心跳
                        yield "event: heartbeat\ndata: {}\n\n"
                except Exception:
                    # 单次拉取失败（含 store OperationalError 等非领域异常）不中断整条流，发心跳保活。
                    yield "event: heartbeat\ndata: {}\n\n"

                await asyncio.sleep(2)
        except asyncio.CancelledError:
            # 客户端断开时正常退出
            pass

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # 禁用 nginx 缓冲
        },
    )


@router.get("/tasks/{task_id}")
async def get_task(request: Request, task_id: str):
    try:
        return success_response(_data(await _facade(request).get_task(task_id)))
    except NetdiskRapidError as exc:
        return _error(exc, status_code=404 if exc.code == "TASK_NOT_FOUND" else 400)


@router.delete("/tasks/{task_id}")
async def delete_task(request: Request, task_id: str):
    try:
        deleted_task_id = await _facade(request).delete_task(task_id)
        return success_response(_data({"task_id": deleted_task_id, "deleted": True}))
    except NetdiskRapidError as exc:
        return _error(exc, status_code=404 if exc.code == "TASK_NOT_FOUND" else 400)


@router.get("/tasks/{task_id}/attempts")
async def list_task_attempts(request: Request, task_id: str):
    try:
        items = await _facade(request).list_attempts(task_id)
        return success_response(_data({"items": list(items)}))
    except NetdiskRapidError as exc:
        return _error(exc, status_code=404 if exc.code == "TASK_NOT_FOUND" else 400)


@router.post("/tasks/{task_id}/retry")
async def retry_task(request: Request, task_id: str):
    if not _is_enabled(request):
        return error_response("NETDISK_RAPID_DISABLED", "netdisk rapid is disabled", status_code=400)
    try:
        return success_response(_data(await _facade(request).retry_task(task_id)), status_code=202)
    except NetdiskRapidError as exc:
        return _error(exc, status_code=404 if exc.code == "TASK_NOT_FOUND" else 400)


@router.post("/tasks/{task_id}/confirm")
async def confirm_task(request: Request, task_id: str):
    if not _is_enabled(request):
        return error_response("NETDISK_RAPID_DISABLED", "netdisk rapid is disabled", status_code=400)
    try:
        return success_response(_data(await _facade(request).confirm_task(task_id)), status_code=202)
    except NetdiskRapidError as exc:
        return _error(exc, status_code=404 if exc.code == "TASK_NOT_FOUND" else 400)


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(request: Request, task_id: str):
    try:
        return success_response(_data(await _facade(request).cancel_task(task_id)))
    except NetdiskRapidError as exc:
        return _error(exc, status_code=404 if exc.code == "TASK_NOT_FOUND" else 400)


@router.get("/batches/{batch_id}")
async def get_batch(request: Request, batch_id: str):
    try:
        return success_response(_data(await _facade(request).get_batch(batch_id)))
    except NetdiskRapidError as exc:
        return _error(exc, status_code=404 if exc.code == "BATCH_NOT_FOUND" else 400)


@router.post("/batches/{batch_id}/retry")
async def retry_batch(request: Request, batch_id: str):
    if not _is_enabled(request):
        return error_response("NETDISK_RAPID_DISABLED", "netdisk rapid is disabled", status_code=400)
    try:
        return success_response(_data(await _facade(request).retry_batch(batch_id)), status_code=202)
    except NetdiskRapidError as exc:
        return _error(exc, status_code=404 if exc.code == "BATCH_NOT_FOUND" else 400)


@router.post("/batches/{batch_id}/cancel")
async def cancel_batch(request: Request, batch_id: str):
    try:
        return success_response(_data(await _facade(request).cancel_batch(batch_id)))
    except NetdiskRapidError as exc:
        return _error(exc, status_code=404 if exc.code == "BATCH_NOT_FOUND" else 400)


# 图片字段只来自 TMDB 元数据或本地 poster_cache，不含凭据；通用脱敏会把
# 暖缓存失败时回退的绝对图床 URL 改成 [REDACTED_URL]，前端就成了坏图。
_MEDIA_IMAGE_FIELDS = frozenset({"poster_url", "backdrop_url"})


def _media_view_data(view: RapidMediaInfoView) -> dict[str, Any]:
    encoded = jsonable_encoder(view)
    return {key: value if key in _MEDIA_IMAGE_FIELDS else _redact(value) for key, value in encoded.items()}


@router.post("/media/resolve")
async def resolve_media(request: Request, payload: RapidMediaResolveRequest):
    """批量解析任务文件名的媒体信息（标题/年份/海报），纯展示装饰。

    不依赖 rapid runtime（facade）：runtime 未就绪或秒传被禁用时同样可用；
    TMDB 未配置时全部返回未匹配（带解析出的标题），前端据此降级占位。
    """
    poster_cache = getattr(request.app.state, "poster_cache", None)
    infos = await resolve_media_infos([item.name for item in payload.items], poster_cache=poster_cache)
    items: dict[str, dict[str, Any]] = {}
    for item in payload.items:
        info = infos.get(item.name)
        if info is None:
            continue
        items[item.key] = _media_view_data(
            RapidMediaInfoView(
                matched=info.matched,
                kind=info.kind if info.kind in {"movie", "tv", "file"} else "file",
                title=info.title,
                year=info.year,
                rating=info.rating,
                poster_url=info.poster_url,
                backdrop_url=info.backdrop_url,
            )
        )
    return success_response({"items": items})
