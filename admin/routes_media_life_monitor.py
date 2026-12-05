"""Read and configure the account-scoped 115 life monitor."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, NonNegativeInt

from admin.media_workflows_http import MediaAPIRoute, get_ready_runtime, media_response, request_context
from admin.media_workflows_models import Revision
from admin.routes_base import get_admin_user
from api.responses import ApiResponse
from services.media_workflows.life_monitor_models import BindingIds, Debounce, LifeMonitorConfig, PollInterval, WatchDirs

router = APIRouter(prefix="/api/media/life-monitor", route_class=MediaAPIRoute, dependencies=[Depends(get_admin_user)], tags=["Media STRM"])
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)]
Admin = Annotated[str, Depends(get_admin_user)]


class MonitorPatch(Revision):
    enabled: bool | None = None
    binding_ids: BindingIds | None = None
    watch_dirs: WatchDirs | None = None
    debounce_seconds: Debounce | None = None
    poll_seconds: PollInterval | None = None


class CursorView(BaseModel):
    time: NonNegativeInt
    id: NonNegativeInt


class BlockedJob(BaseModel):
    job_id: str
    state: Literal["failed", "partial_success", "cancelled", "waiting_review"]
    error_code: str | None


class LifeMonitorAccountView(BaseModel):
    binding_id: str
    cursor: CursorView | None
    last_poll_at_ms: NonNegativeInt | None
    error_code: str | None
    pending_count: NonNegativeInt
    blocked_jobs: list[BlockedJob]


class MonitorView(BaseModel):
    revision: int
    config: LifeMonitorConfig
    accounts: list[LifeMonitorAccountView]


@router.get("", response_model=ApiResponse[MonitorView])
async def status(request: Request):
    monitor = get_ready_runtime(request).life_monitor
    return media_response(MonitorView.model_validate(await monitor.status()))


@router.patch("", response_model=ApiResponse[MonitorView])
async def configure(request: Request, body: MonitorPatch, key: Key, user: Admin):
    monitor = get_ready_runtime(request).life_monitor
    patch = body.model_dump(exclude_unset=True, exclude={"expected_revision"})
    status, result = await monitor.configure(request_context(request, user), key, body.expected_revision, patch)
    return media_response(MonitorView.model_validate(result), status)


@router.post("/restart", response_model=ApiResponse[MonitorView])
async def restart(request: Request, body: Revision, key: Key, user: Admin):
    """Enable the monitor, clear every account's poll error and poll again now; start and stop are PATCH enabled."""
    monitor = get_ready_runtime(request).life_monitor
    status, result = await monitor.configure(request_context(request, user), key, body.expected_revision, {"enabled": True}, restart=True)
    return media_response(MonitorView.model_validate(result), status)
