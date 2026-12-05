"""Task controls for the multi-mapping STRM page."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import Field

from admin.media_workflows_http import ExpectedRevision, MediaAPIRoute, get_ready_runtime, media_response, request_context
from admin.media_workflows_models import JobView, Page, ReceiptView, Revision
from admin.routes_base import get_admin_user
from api.responses import ApiResponse
from application.usecases.media_workflows import LIBRARY_OWNER
from services.media_workflows.config import PostprocessConfig
from services.media_workflows.stores.strm import StrmSchedule
from services.media_workflows.strm.task_models import StrmTaskDefinition, TaskMapping

router = APIRouter(prefix="/api/media/strm-tasks", route_class=MediaAPIRoute, dependencies=[Depends(get_admin_user)], tags=["Media STRM"])
Admin = Annotated[str, Depends(get_admin_user)]
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)]
Limit = Annotated[int, Query(ge=1, le=200)]


class StrmTaskView(StrmTaskDefinition):
    task_id: str
    revision: int
    archived: bool
    next_run_at_ms: int | None
    last_job_id: str | None
    last_state: str | None


class TaskPatch(Revision):
    name: str | None = None
    binding_id: str | None = None
    base_url: str | None = None
    enabled: bool | None = None
    schedule: StrmSchedule | None = None
    path_mappings: list[TaskMapping] | None = Field(None, max_length=100)
    postprocess: PostprocessConfig | None = None
    task_timeout_seconds: int | None = Field(None, gt=0)


@router.get("", response_model=ApiResponse[Page[StrmTaskView]])
async def tasks(request: Request):
    rows = await get_ready_runtime(request).strm_tasks.list()
    return media_response(Page[StrmTaskView].model_validate(rows))


@router.post("", response_model=ApiResponse[StrmTaskView], status_code=201)
async def create(request: Request, body: StrmTaskDefinition, key: Key, user: Admin):
    status, data = await get_ready_runtime(request).strm_tasks.save(request_context(request, user), key, body.model_dump(exclude_unset=True))
    return media_response(StrmTaskView.model_validate(data), status)


@router.get("/{task_id}", response_model=ApiResponse[StrmTaskView])
async def get(request: Request, task_id: str):
    data = await get_ready_runtime(request).strm_tasks.get(task_id)
    return media_response(StrmTaskView.model_validate(data))


@router.patch("/{task_id}", response_model=ApiResponse[StrmTaskView])
async def update(request: Request, task_id: str, body: TaskPatch, key: Key, user: Admin):
    status, data = await get_ready_runtime(request).strm_tasks.save(
        request_context(request, user),
        key,
        body.model_dump(exclude_unset=True, exclude={"expected_revision"}),
        task_id=task_id,
        revision=body.expected_revision,
    )
    return media_response(StrmTaskView.model_validate(data), status)


@router.delete("/{task_id}", response_model=ApiResponse[StrmTaskView])
async def archive(request: Request, task_id: str, expected_revision: ExpectedRevision, key: Key, user: Admin):
    status, data = await get_ready_runtime(request).strm_tasks.save(
        request_context(request, user), key, {}, task_id=task_id, revision=expected_revision, archived=True
    )
    return media_response(StrmTaskView.model_validate(data), status)


@router.post("/{task_id}/runs", response_model=ApiResponse[ReceiptView], status_code=202)
async def run(request: Request, task_id: str, body: Revision, key: Key, user: Admin):
    status, data = await get_ready_runtime(request).strm_tasks.run(request_context(request, user), key, task_id, body.expected_revision)
    return media_response(ReceiptView.model_validate(data), status)


@router.get("/{task_id}/history", response_model=ApiResponse[Page[JobView]])
async def history(request: Request, task_id: str, limit: Limit = 50, cursor: str | None = None):
    runtime = get_ready_runtime(request)
    await runtime.strm_tasks.get(task_id)
    rows = await runtime.jobs.list(owner_key=LIBRARY_OWNER, view="history", kind="strm.task", subject_ref=task_id, limit=limit, cursor=cursor)
    return media_response(Page[JobView].model_validate(rows))
