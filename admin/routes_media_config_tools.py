"""Portable media configuration and administrator-triggered service diagnostics."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Form, Header, Request, UploadFile
from fastapi.responses import JSONResponse
from pydantic import AfterValidator, BaseModel, PositiveInt, ValidationError

from admin.media_workflows_http import MediaAPIRoute, get_ready_runtime, media_response, request_context
from admin.media_workflows_models import Revision
from admin.routes_base import get_admin_user
from api.responses import ApiResponse
from application.usecases.media_workflows.config_tools import (
    ChannelDocument,
    MappingDocument,
    export_config,
    import_config,
    notification_status,
    probe_pansou,
    probe_proxy,
    queue_test_notification,
)
from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.strm.url_parameters import DEFAULT_PARAMETERS, validate_parameters

router = APIRouter(prefix="/api/media/config-tools", route_class=MediaAPIRoute, dependencies=[Depends(get_admin_user)], tags=["Media Configuration"])
Admin = Annotated[str, Depends(get_admin_user)]
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)]


class ChannelImport(Revision):
    mode: Literal["merge", "replace"] = "merge"
    skip_existing: bool = True
    document: ChannelDocument


class MappingImport(Revision):
    mode: Literal["merge", "replace"] = "merge"
    document: MappingDocument


class ImportResult(BaseModel):
    revision: int
    total: int
    added: list[str | int]
    updated: list[str | int]
    skipped: list[str | int]


class ProbeResult(BaseModel):
    success: bool
    code: str | None = None
    protocol: Literal["http", "socks5"] | None = None
    response_size: int | None = None
    status: str | None = None
    auth_enabled: bool | None = None
    plugins_enabled: bool | None = None
    plugin_count: int | None = None
    channels_count: int | None = None


class NotificationTest(BaseModel):
    channel: Literal["all", "telegram"] = "all"


class NotificationTestResult(BaseModel):
    event_id: str
    state: Literal["pending"]
    revision: int


class TelegramNotificationStatus(BaseModel):
    enabled: bool
    configured: bool
    state: Literal["disabled", "dry_run", "unconfigured", "ready"]


class NotificationStatus(BaseModel):
    telegram: TelegramNotificationStatus


class StrmUrlParameters(Revision):
    parameters: Annotated[dict[str, str], AfterValidator(validate_parameters)]


class StrmUrlParameterView(BaseModel):
    revision: int
    parameters: dict[str, str]
    defaults: dict[str, str]


@router.get("/strm-url-params", response_model=ApiResponse[StrmUrlParameterView])
async def get_strm_url_parameters(request: Request):
    row = await get_ready_runtime(request).config.get()
    return media_response({"revision": row["revision"], "parameters": row["values"]["strm"]["url_parameters"], "defaults": DEFAULT_PARAMETERS})


@router.put("/strm-url-params", response_model=ApiResponse[StrmUrlParameterView])
async def put_strm_url_parameters(request: Request, body: StrmUrlParameters, key: Key, user: Admin):
    runtime = get_ready_runtime(request)
    status, row = await runtime.config_commands.patch(
        request_context(request, user), key, body.expected_revision, {"strm": {"url_parameters": body.parameters}}
    )
    return media_response({"revision": row["revision"], "parameters": row["values"]["strm"]["url_parameters"], "defaults": DEFAULT_PARAMETERS}, status)


class ConfigDownload(JSONResponse):
    media_type = "application/octet-stream"


async def _uploaded(file, model):
    try:
        contents = await file.read(2_097_153)
        if len(contents) > 2_097_152:
            raise MediaWorkflowError("VALIDATION_ERROR", "导入文件大于2 MiB")
        return model.model_validate_json(contents)
    except ValidationError:
        raise MediaWorkflowError("VALIDATION_ERROR", "导入的 JSON 文件格式或字段无效") from None
    finally:
        await file.close()


@router.post("/channels/import-file", response_model=ApiResponse[ImportResult])
async def upload_channels(
    request: Request,
    file: UploadFile,
    expected_revision: Annotated[PositiveInt, Form()],
    key: Key,
    user: Admin,
    mode: Annotated[Literal["merge", "replace"], Form()] = "merge",
    skip_existing: Annotated[bool, Form()] = True,
):
    body = ChannelImport(expected_revision=expected_revision, mode=mode, skip_existing=skip_existing, document=await _uploaded(file, ChannelDocument))
    return await import_channels(request, body, key, user)


@router.post("/season-mappings/import-file", response_model=ApiResponse[ImportResult])
async def upload_mappings(
    request: Request,
    file: UploadFile,
    expected_revision: Annotated[PositiveInt, Form()],
    key: Key,
    user: Admin,
    mode: Annotated[Literal["merge", "replace"], Form()] = "merge",
):
    body = MappingImport(expected_revision=expected_revision, mode=mode, document=await _uploaded(file, MappingDocument))
    return await import_mappings(request, body, key, user)


@router.get("/channels/export", response_model=ChannelDocument, response_class=ConfigDownload)
async def export_channels(request: Request, user: Admin):
    data = await export_config(get_ready_runtime(request), "channels", user)
    return ConfigDownload(data, headers={"Content-Disposition": 'attachment; filename="tg_channels_export.json"'})


@router.get("/season-mappings/export", response_model=MappingDocument, response_class=ConfigDownload)
async def export_mappings(request: Request, user: Admin):
    data = await export_config(get_ready_runtime(request), "mappings", user)
    return ConfigDownload(data, headers={"Content-Disposition": 'attachment; filename="season-mappings.json"'})


@router.post("/channels/import", response_model=ApiResponse[ImportResult])
async def import_channels(request: Request, body: ChannelImport, key: Key, user: Admin):
    status, result = await import_config(get_ready_runtime(request), "channels", body, key, f"admin:{user}")
    return media_response(ImportResult.model_validate(result), status)


@router.post("/season-mappings/import", response_model=ApiResponse[ImportResult])
async def import_mappings(request: Request, body: MappingImport, key: Key, user: Admin):
    status, result = await import_config(get_ready_runtime(request), "mappings", body, key, f"admin:{user}")
    return media_response(ImportResult.model_validate(result), status)


@router.post("/telegram-proxy/test", response_model=ApiResponse[ProbeResult])
async def test_proxy(request: Request):
    return media_response(await probe_proxy(get_ready_runtime(request), detect=False))


@router.post("/telegram-proxy/detect", response_model=ApiResponse[ProbeResult])
async def detect_proxy(request: Request):
    return media_response(await probe_proxy(get_ready_runtime(request), detect=True))


@router.post("/pansou/test", response_model=ApiResponse[ProbeResult])
async def test_pansou(request: Request):
    return media_response(await probe_pansou(get_ready_runtime(request)))


@router.get("/notifications/status", response_model=ApiResponse[NotificationStatus])
async def get_notification_status(request: Request):
    return media_response(NotificationStatus.model_validate(notification_status(get_ready_runtime(request))))


@router.post("/notifications/test", response_model=ApiResponse[NotificationTestResult], status_code=202)
async def test_notification(request: Request, body: NotificationTest, key: Key, user: Admin):
    status, result = await queue_test_notification(get_ready_runtime(request), request_context(request, user), body.channel, key)
    return media_response(NotificationTestResult.model_validate(result), status)
