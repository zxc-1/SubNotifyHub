from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request

from admin.media_workflows_http import MediaAPIRoute, get_media_runtime, get_ready_runtime, media_response, request_context
from admin.media_workflows_models import CapabilitiesView, ConfigPatch, ConfigView, HealthView, QueuePatch, QueueView
from admin.routes_base import get_admin_user
from api.responses import ApiResponse

router = APIRouter(prefix="/api/media", route_class=MediaAPIRoute, dependencies=[Depends(get_admin_user)])
RequestKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)]


@router.get("/capabilities", response_model=ApiResponse[CapabilitiesView])
async def capabilities(request: Request):
    return media_response(CapabilitiesView.model_validate(await get_media_runtime(request).capabilities()))


@router.get("/health", response_model=ApiResponse[HealthView])
async def health(request: Request):
    return media_response(HealthView.model_validate(await get_media_runtime(request).health()))


@router.get("/config", response_model=ApiResponse[ConfigView])
async def config(request: Request):
    return media_response(ConfigView.model_validate(await get_ready_runtime(request).config.get()))


@router.patch("/config", response_model=ApiResponse[ConfigView])
async def update_config(request: Request, body: ConfigPatch, key: RequestKey, user: str = Depends(get_admin_user)):
    runtime = get_ready_runtime(request)
    status, result = await runtime.config_commands.patch(request_context(request, user), key, body.expected_revision, body.patch)
    await runtime.refresh_limits()
    return media_response(ConfigView.model_validate(result), status)


@router.patch("/queue", response_model=ApiResponse[QueueView])
async def update_queue(request: Request, body: QueuePatch, key: RequestKey, user: str = Depends(get_admin_user)):
    runtime = get_ready_runtime(request)
    status, result = await runtime.config_commands.queue(request_context(request, user), key, **body.model_dump())
    return media_response(QueueView.model_validate(result), status)
