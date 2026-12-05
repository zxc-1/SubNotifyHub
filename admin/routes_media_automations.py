"""Administrator endpoints for scheduled auto-save and organization tasks."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, Field, PositiveInt, SecretStr

from admin.media_workflows_http import MediaAPIRoute, get_ready_runtime, media_response, request_context
from admin.media_workflows_models import Body, JobView, Page, ReceiptView, Revision
from admin.routes_base import get_admin_user
from api.responses import ApiResponse
from services.media_workflows.automation_models import CreateDefinition, Definition, Id, Kind

router = APIRouter(prefix="/api/media/automation-tasks", route_class=MediaAPIRoute, dependencies=[Depends(get_admin_user)])
Admin = Annotated[str, Depends(get_admin_user)]
RequestKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)]
Limit = Annotated[int, Query(ge=1, le=200)]


class ShareSource(Body):
    url: Id
    password: SecretStr | None = None


class DefinitionUpdate(Revision):
    patch: dict = Field(default_factory=dict)
    source: ShareSource | None = None


class TaskView(BaseModel):
    task_id: str
    revision: PositiveInt
    archived: bool
    source_configured: bool
    next_run_at: str | None
    definition: Definition

    @classmethod
    def project(cls, data: dict):
        meta = {key: data[key] for key in ("task_id", "revision", "archived", "source_configured", "next_run_at")}
        return cls(**meta, definition={key: value for key, value in data.items() if key not in meta})


class TaskPage(BaseModel):
    items: list[TaskView]
    total: int
    next_cursor: str | None


@router.get("", response_model=ApiResponse[TaskPage])
async def list_tasks(request: Request, kind: Kind | None = None, limit: Limit = 50, cursor: str | None = None):
    page = await get_ready_runtime(request).automations.list(kind, limit, cursor)
    return media_response(TaskPage(**{**page, "items": [TaskView.project(item) for item in page["items"]]}))


@router.post("", response_model=ApiResponse[TaskView], status_code=201)
async def create_task(request: Request, body: CreateDefinition, key: RequestKey, user: Admin):
    status, value = await get_ready_runtime(request).automations.create(request_context(request, user), key, body)
    return media_response(TaskView.project(value), status)


@router.get("/{task_id}", response_model=ApiResponse[TaskView])
async def get_task(request: Request, task_id: str):
    return media_response(TaskView.project(await get_ready_runtime(request).automations.get(task_id)))


@router.patch("/{task_id}", response_model=ApiResponse[TaskView])
async def update_task(request: Request, task_id: str, body: DefinitionUpdate, key: RequestKey, user: Admin):
    source = (body.source.url, body.source.password.get_secret_value() if body.source.password else None) if body.source else None
    status, value = await get_ready_runtime(request).automations.update(
        request_context(request, user), key, task_id, body.expected_revision, body.patch, source=source
    )
    return media_response(TaskView.project(value), status)


@router.post("/{task_id}/archive", response_model=ApiResponse[TaskView])
async def archive_task(request: Request, task_id: str, body: Revision, key: RequestKey, user: Admin):
    status, value = await get_ready_runtime(request).automations.update(
        request_context(request, user), key, task_id, body.expected_revision, {"enabled": False}, archive=True
    )
    return media_response(TaskView.project(value), status)


@router.post("/{task_id}/runs", response_model=ApiResponse[ReceiptView], status_code=202)
async def run_task(request: Request, task_id: str, body: Revision, key: RequestKey, user: Admin):
    status, value = await get_ready_runtime(request).automations.run(request_context(request, user), key, task_id, body.expected_revision)
    return media_response(ReceiptView.model_validate(value), status)


@router.get("/{task_id}/history", response_model=ApiResponse[Page[JobView]])
async def task_history(request: Request, task_id: str, limit: Limit = 50, cursor: str | None = None):
    data = await get_ready_runtime(request).automations.history(task_id, limit, cursor)
    return media_response(Page[JobView].model_validate(data))
