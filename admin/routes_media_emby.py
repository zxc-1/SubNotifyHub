"""The single integration-configured Emby server: behaviour settings, item sync and deletion review."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, Field, NonNegativeInt, StringConstraints

from admin.media_workflows_http import MediaAPIRoute, get_ready_runtime, media_response, request_context
from admin.media_workflows_models import Body, ReceiptView, Revision
from admin.routes_base import get_admin_user
from api.responses import ApiResponse
from services.media_workflows.emby_remote import EmbyEvent

router = APIRouter(prefix="/api/media/emby/server", route_class=MediaAPIRoute, dependencies=[Depends(get_admin_user)])
Admin = Annotated[str, Depends(get_admin_user)]
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Window = Annotated[int, Field(ge=0, le=3600)]
ProxyPort = Annotated[int, Field(ge=1024, le=65535)]


class EmbyServerSettings(Body):
    """Behaviour settings only; the address and API key come from EMBY_BASE_URL / EMBY_API_KEY."""

    expected_revision: NonNegativeInt = Field(description="Current revision; 0 before the settings were first saved")
    name: Name | None = None
    enabled: bool | None = None
    notifications: bool | None = None
    events: list[EmbyEvent] | None = Field(None, max_length=7)
    aggregate_seconds: Window | None = None
    delete_strm: bool | None = None
    delete_cloud: bool | None = None
    proxy_port: ProxyPort | None = None


class EmbyServerView(BaseModel):
    server_id: str | None = Field(description="Emby-reported server ID the settings are bound to; null before the first save")
    revision: NonNegativeInt
    name: str
    url: str = Field(description="EMBY_BASE_URL from the integration settings, read-only")
    configured: bool = Field(description="Whether the integration settings contain both an Emby address and API key")
    enabled: bool
    notifications: bool
    events: list[EmbyEvent]
    aggregate_seconds: int
    delete_strm: bool
    delete_cloud: bool
    proxy_port: int | None = None
    proxy_running: bool = False
    restart_required: bool = False


class EmbyItemSyncView(BaseModel):
    server_id: str
    scanned: NonNegativeInt
    observed: NonNegativeInt


class EmbyDeletionReconcileView(ReceiptView):
    state: Literal["reconciling"]
    created: Literal[False]


@router.get("", response_model=ApiResponse[EmbyServerView])
async def server(request: Request):
    return media_response(await get_ready_runtime(request).emby_servers.get())


@router.patch("", response_model=ApiResponse[EmbyServerView])
async def update(request: Request, body: EmbyServerSettings, key: Key, user: Admin):
    status, result = await get_ready_runtime(request).emby_servers.save(request_context(request, user), key, body.model_dump(exclude_unset=True))
    return media_response(result, status)


@router.post("/verify", response_model=ApiResponse[EmbyServerView])
async def verify(request: Request, body: Revision, key: Key, user: Admin):
    status, result = await get_ready_runtime(request).emby_servers.verify(request_context(request, user), key, body.expected_revision)
    return media_response(result, status)


@router.post("/sync-items", response_model=ApiResponse[EmbyItemSyncView])
async def sync_items(request: Request, body: Revision, key: Key, user: Admin):
    status, result = await get_ready_runtime(request).emby_servers.request_sync(request_context(request, user), key, body.expected_revision)
    return media_response(EmbyItemSyncView.model_validate(result), status)


@router.post("/deletions/{job_id}/reconcile", response_model=ApiResponse[EmbyDeletionReconcileView], status_code=202)
async def reconcile_deletion(request: Request, job_id: str, body: Revision, key: Key, user: Admin):
    runtime = get_ready_runtime(request)
    current = await runtime.emby_servers.current()
    server_id = current["server_id"] if current else ""
    status, result = await runtime.emby_deletions.request_reconcile(request_context(request, user), key, server_id, job_id, body.expected_revision)
    return media_response(EmbyDeletionReconcileView.model_validate(result), status)
