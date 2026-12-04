"""Authenticated preview and execution endpoints for native media plans."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, StringConstraints

from admin.media_workflows_http import MediaAPIRoute, get_ready_runtime, media_response, request_context
from admin.media_workflows_models import Page, ReceiptView, Revision
from admin.routes_base import get_admin_user
from api.responses import ApiResponse
from application.usecases.media_workflows import LIBRARY_OWNER
from services.media_workflows.stores.events import timestamp

router = APIRouter(prefix="/api/media", route_class=MediaAPIRoute, dependencies=[Depends(get_admin_user)])

RequestKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)]
Limit = Annotated[int, Query(ge=1, le=200)]


class ExecutePlan(Revision):
    digest: Annotated[str, StringConstraints(min_length=1, max_length=256)]


class PlanSummary(BaseModel):
    total_actions: int
    counts_by_kind: dict[str, int]


class SourceCleanupView(BaseModel):
    mode: Literal["empty_only", "reviewed_nonvideo"]
    directories: list[dict]
    files: list[dict]


class PlanView(BaseModel):
    plan_id: str
    job_id: str
    kind: Literal["organize", "strm", "strm_cleanup", "strm_adopt", "share_receive"]
    state: Literal["building", "ready", "executing", "complete", "partial", "stale", "cancelled"]
    revision: int
    digest: str
    expires_at: str
    summary: PlanSummary
    conflicts: list[dict]
    execution_job_id: str | None = None
    source_cleanup: SourceCleanupView | None = None


class PlanActionError(BaseModel):
    code: str


class PlanActionView(BaseModel):
    action_id: str
    ordinal: int
    kind: str
    file_ref: dict
    before: dict
    after: dict
    depends_on: list[str]
    state: Literal["pending", "dispatched", "confirmed", "failed", "unknown", "skipped"]
    error: PlanActionError | None = None


class DefinitionCounts(BaseModel):
    total: int
    enabled: int


class ExternalDefinitionCounts(BaseModel):
    available: bool
    counts: DefinitionCounts | None = None


class DefinitionSummary(BaseModel):
    subscription: DefinitionCounts
    strm_profile: DefinitionCounts
    telegram_command: DefinitionCounts
    auto_transfer: ExternalDefinitionCounts
    scheduled_organization: ExternalDefinitionCounts


@router.get("/plans/{plan_id}", response_model=ApiResponse[PlanView])
async def get_plan(request: Request, plan_id: str):
    value = await get_ready_runtime(request).plans.get(plan_id, owner_key=LIBRARY_OWNER)
    inputs = value["inputs"]
    if inputs.get("source_cleanup") is not None:
        value["source_cleanup"] = {
            "mode": inputs.get("source_cleanup_mode", "empty_only"),
            "directories": inputs["source_cleanup"],
            "files": inputs.get("source_cleanup_files", []),
        }
    value["expires_at"] = timestamp(value["expires_at_ms"])
    return media_response(PlanView.model_validate(value))


@router.get("/plans/{plan_id}/actions", response_model=ApiResponse[Page[PlanActionView]])
async def get_plan_actions(request: Request, plan_id: str, limit: Limit = 50, cursor: str | None = None):
    page = await get_ready_runtime(request).plans.actions(plan_id, limit=limit, cursor=cursor, owner_key=LIBRARY_OWNER)
    for action in page["items"]:
        if action["error_code"] is not None:
            action["error"] = {"code": action["error_code"]}
    return media_response(Page[PlanActionView].model_validate(page))


@router.post("/plans/{plan_id}/execute", response_model=ApiResponse[ReceiptView], status_code=202)
async def execute_plan(request: Request, plan_id: str, body: ExecutePlan, key: RequestKey, user: str = Depends(get_admin_user)):
    runtime = get_ready_runtime(request)
    status, receipt = await runtime.plan_commands.execute(request_context(request, user), key, plan_id, owner_key=LIBRARY_OWNER, **body.model_dump())
    return media_response(ReceiptView.model_validate(receipt), status)


@router.get("/task-definitions/summary", response_model=ApiResponse[DefinitionSummary])
async def task_definition_summary(request: Request):
    runtime = get_ready_runtime(request)
    data = await runtime.schedules.statistics(owner_key=LIBRARY_OWNER)
    counts = await runtime.schedules.automation_counts()
    return media_response(
        DefinitionSummary(
            **data,
            auto_transfer=ExternalDefinitionCounts(available=True, counts=counts["auto_save"]),
            scheduled_organization=ExternalDefinitionCounts(available=True, counts=counts["organize"]),
        )
    )
