from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse

from api.responses import error_response, success_response
from services.netdisk_rapid.api_schemas import (
    RapidMediaInfoView,
    RapidMediaResolveRequest,
    RapidOpenListCapabilitiesView,
    RapidOpenListProviderCapabilityView,
    RapidTaskCreateRequest,
)
from services.netdisk_rapid.errors import NetdiskRapidError
from services.netdisk_rapid.media_enrichment import resolve_media_infos
from services.netdisk_rapid.models import TaskStatus
from services.netdisk_rapid.openlist_capabilities import OpenListCapabilities
from services.netdisk_rapid.provider_registry import dynamic_openlist_provider_specs
from services.netdisk_rapid.sanitization import redact_sensitive_text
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
    return error_response(exc.code, redact_sensitive_text(exc.message), status_code=status_code)


def _capability_view(capabilities: OpenListCapabilities) -> RapidOpenListCapabilitiesView:
    discovered = {item.provider: item for item in capabilities.providers}
    providers: list[RapidOpenListProviderCapabilityView] = []
    for spec in dynamic_openlist_provider_specs():
        item = discovered.get(spec.name)
        if capabilities.mode == "legacy_create_probe":
            status = "legacy"
            message = None
        elif item is None or not item.temporary_storage:
            # 先判「此版能否支持」：temporary_storage=False → 不支持（配账号也无效）。
            status = "unsupported"
            message = redact_sensitive_text(item.message) if item is not None and item.message else None
        elif not item.configured:
            # 再判「账号/驱动配没配」：支持但未配置。
            status = "not_configured"
            message = redact_sensitive_text(item.message) if item.message else None
        else:
            status = "ready"
            message = redact_sensitive_text(item.message) if item.message else None
        providers.append(
            RapidOpenListProviderCapabilityView(
                provider=spec.name,
                label=spec.display_name,
                status=status,
                message=message,
            )
        )
    return RapidOpenListCapabilitiesView(
        mode=capabilities.mode,
        checked_at=capabilities.checked_at,
        providers=providers,
    )


@router.get("/capabilities")
async def get_openlist_capabilities(request: Request, refresh: bool = False):
    try:
        capabilities = await _facade(request).get_openlist_capabilities(refresh=refresh)
        return success_response(_data(_capability_view(capabilities)))
    except NetdiskRapidError as exc:
        return _error(exc)


def _is_masked_secret(value: str) -> bool:
    text = str(value or "").strip()
    return not text or text == "__SECRET_UNCHANGED__" or "*" in text


def _probe_gateway_builder(request: Request):
    """Resolve the one-shot gateway builder (tests may inject one on app.state)."""
    override = getattr(request.app.state, "_probe_gateway_builder", None)
    if override is not None:
        return override
    from services.netdisk_rapid.runtime_factory import build_probe_capability_gateway

    return build_probe_capability_gateway


@router.post("/capabilities/probe")
async def probe_openlist_capabilities(request: Request):
    """探测「表单当前值」而非运行时固化配置：实现保存前的"测试连接"。

    - base_url 留空时回退已保存值；token 为脱敏占位（含 * 或 __SECRET_UNCHANGED__）时回退已保存真值。
    - 用一次性网关（极短 TTL）直连 OpenList，与运行时单例互不影响。
    """
    try:
        payload = await request.json()
    except ValueError:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}

    settings = getattr(request.app.state, "settings", None)
    if settings is None:
        settings = get_settings()

    base_url = str(payload.get("base_url") or "").strip().rstrip("/")
    if not base_url:
        base_url = str(getattr(settings, "NETDISK_RAPID_OPENLIST_BASE_URL", "") or "").strip().rstrip("/")

    token = str(payload.get("token") or "").strip()
    if _is_masked_secret(token):
        token = str(getattr(settings, "NETDISK_RAPID_OPENLIST_TOKEN", "") or "").strip()

    if not base_url or not token:
        return error_response("RAPID_PROBE_CONFIG_MISSING", "缺少 PowerList Base URL 或 Token", status_code=400)

    builder = _probe_gateway_builder(request)
    try:
        gateway = builder(base_url=base_url, token=token)
        capabilities = await gateway.get_capabilities(refresh=True)
        return success_response(_data(_capability_view(capabilities)))
    except NetdiskRapidError as exc:
        return _error(exc)


@router.post("/tasks")
async def submit_task(request: Request, payload: RapidTaskCreateRequest):
    if not _is_enabled(request):
        return error_response("NETDISK_RAPID_DISABLED", "netdisk rapid is disabled", status_code=400)
    try:
        facade = _facade(request)
        if payload.targets is not None:
            if not payload.targets:
                raise NetdiskRapidError("RAPID_TARGETS_REQUIRED", "multi-target submit needs at least one target")
            if payload.source_type not in {"openlist_path", "openlist_share"}:
                raise NetdiskRapidError("RAPID_MULTI_TARGET_SOURCE_UNSUPPORTED", "multi-target submit supports openlist_path or openlist_share only")
            receipt = await facade.submit_multi_target(
                source_type=payload.source_type,
                source_path=str(payload.path) if payload.source_type == "openlist_path" else (payload.entry_path or str(payload.share_id)),
                targets=[(item.target_type, item.target_cid) for item in payload.targets],
                share_id=payload.share_id,
                password=payload.password,
                entry_path=payload.entry_path,
            )
            return success_response(_data(receipt), status_code=202)
        if payload.source_type == "share_url":
            receipt = await facade.submit_share(
                raw_url=str(payload.raw_url),
                password=payload.password,
                target_cid=payload.target_cid,
                target_type=payload.target_type,
            )
        elif payload.source_type == "openlist_path":
            receipt = await facade.submit_openlist_path(
                path=str(payload.path),
                target_cid=payload.target_cid,
                target_type=payload.target_type,
            )
        elif payload.source_type == "openlist_share":
            receipt = await facade.submit_openlist_share(
                share_id=str(payload.share_id),
                password=payload.password,
                entry_path=payload.entry_path,
                target_cid=payload.target_cid,
                target_type=payload.target_type,
            )
        else:
            receipt = await facade.submit_openlist_directory(
                path=str(payload.path),
                target_cid=payload.target_cid,
                target_type=payload.target_type,
                options=payload.rapid_batch_options(),
            )
        return success_response(_data(receipt), status_code=202)
    except NetdiskRapidError as exc:
        return _error(exc)


@router.get("/tasks")
async def list_tasks(request: Request, limit: int = 50, cursor: str | None = None, status: str | None = None):
    if status is not None and status not in _TASK_STATUS_VALUES:
        return error_response("VALIDATION_ERROR", f"unknown task status: {status}", status_code=400)
    try:
        facade = _facade(request)
        items, next_cursor = await facade.list_task_page(limit=max(1, min(limit, 100)), cursor=cursor, status=status)
        return success_response(_data({"items": list(items), "next_cursor": next_cursor}))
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


@router.post("/media/resolve")
async def resolve_media(request: Request, payload: RapidMediaResolveRequest):
    """批量解析任务文件名的媒体信息（标题/年份/海报），纯展示装饰。

    不依赖 rapid runtime（facade）：runtime 未就绪或秒传被禁用时同样可用；
    TMDB 未配置时全部返回未匹配（带解析出的标题），前端据此降级占位。
    """
    poster_cache = getattr(request.app.state, "poster_cache", None)
    infos = await resolve_media_infos([item.name for item in payload.items], poster_cache=poster_cache)
    items: dict[str, RapidMediaInfoView] = {}
    for item in payload.items:
        info = infos.get(item.name)
        if info is None:
            continue
        items[item.key] = RapidMediaInfoView(
            matched=info.matched,
            kind=info.kind if info.kind in {"movie", "tv", "file"} else "file",
            title=info.title,
            year=info.year,
            rating=info.rating,
            poster_url=info.poster_url,
            backdrop_url=info.backdrop_url,
        )
    return success_response(_data({"items": items}))
