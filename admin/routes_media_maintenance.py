"""Administrator maintenance schedules, password settings, and review commands."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, Field, NonNegativeInt, SecretStr, field_validator

from admin.media_workflows_http import ExpectedRevision, MediaAPIRoute, get_ready_runtime, media_response, request_context
from admin.media_workflows_models import Body, JobView, Page, ReceiptView, Revision
from admin.routes_base import get_admin_user
from api.responses import ApiResponse
from services.media_workflows.maintenance_models import MaintenanceDefinition, MaintenanceKind

router = APIRouter(prefix="/api/media", route_class=MediaAPIRoute, dependencies=[Depends(get_admin_user)])
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)]
Admin = Annotated[str, Depends(get_admin_user)]


class MaintenanceView(MaintenanceDefinition):
    task_id: str
    revision: int
    archived: bool
    next_run_at_ms: int | None


class MaintenancePage(BaseModel):
    items: list[MaintenanceView]
    total: int


class MaintenanceUpdate(Revision):
    patch: dict


class PasswordUpdate(Body):
    expected_revision: NonNegativeInt
    password: SecretStr | None

    @field_validator("password")
    @classmethod
    def validate_password(cls, value):
        if value is not None:
            password = value.get_secret_value()
            if len(password) != 6 or not password.isascii() or not password.isdecimal():
                raise ValueError("115 recycle password must be exactly six digits")
        return value


class PasswordView(BaseModel):
    binding_id: str
    configured: bool
    revision: int


class Review(Revision):
    operation_key: str = Field(min_length=1, max_length=256)
    resolution: Literal["completed", "not_applied"]


def _service(request):
    return get_ready_runtime(request).maintenance


@router.get("/maintenance-tasks", response_model=ApiResponse[MaintenancePage])
async def list_tasks(request: Request, kind: MaintenanceKind | None = None):
    return media_response(await _service(request).list(kind))


@router.post("/maintenance-tasks", response_model=ApiResponse[MaintenanceView], status_code=201)
async def create_task(request: Request, body: MaintenanceDefinition, key: Key, user: Admin):
    status, result = await _service(request).create(request_context(request, user), key, body)
    return media_response(result, status)


@router.get("/maintenance-tasks/{task_id}", response_model=ApiResponse[MaintenanceView])
async def get_task(request: Request, task_id: str):
    return media_response(await _service(request).get(task_id))


@router.patch("/maintenance-tasks/{task_id}", response_model=ApiResponse[MaintenanceView])
async def update_task(request: Request, task_id: str, body: MaintenanceUpdate, key: Key, user: Admin):
    status, result = await _service(request).update(request_context(request, user), key, task_id, body.expected_revision, body.patch)
    return media_response(result, status)


@router.delete("/maintenance-tasks/{task_id}", response_model=ApiResponse[MaintenanceView])
async def archive_task(request: Request, task_id: str, expected_revision: ExpectedRevision, key: Key, user: Admin):
    status, result = await _service(request).update(request_context(request, user), key, task_id, expected_revision, {}, archive=True)
    return media_response(result, status)


@router.post("/maintenance-tasks/{task_id}/runs", response_model=ApiResponse[ReceiptView], status_code=202)
async def run_task(request: Request, task_id: str, body: Revision, key: Key, user: Admin):
    status, result = await _service(request).run(request_context(request, user), key, task_id, body.expected_revision)
    return media_response(result, status)


@router.get("/maintenance-tasks/{task_id}/history", response_model=ApiResponse[Page[JobView]])
async def history(request: Request, task_id: str, limit: Annotated[int, Query(ge=1, le=200)] = 50, cursor: str | None = None):
    return media_response(await _service(request).history(task_id, limit, cursor))


@router.get("/maintenance/recycle-passwords/{binding_id}", response_model=ApiResponse[PasswordView])
async def get_password(request: Request, binding_id: str):
    return media_response(await _service(request).password(binding_id))


@router.put("/maintenance/recycle-passwords/{binding_id}", response_model=ApiResponse[PasswordView])
async def save_password(request: Request, binding_id: str, body: PasswordUpdate, key: Key, user: Admin):
    password = body.password.get_secret_value() if body.password is not None else None
    status, result = await _service(request).save_password(request_context(request, user), key, binding_id, body.expected_revision, password)
    return media_response(result, status)


@router.post("/maintenance/recycle/{binding_id}/runs", response_model=ApiResponse[ReceiptView], status_code=202)
async def clear_recycle(request: Request, binding_id: str, key: Key, user: Admin):
    status, result = await _service(request).clear_account(request_context(request, user), key, binding_id)
    return media_response(result, status)


@router.post("/maintenance/runs/{job_id}/review", response_model=ApiResponse[dict])
async def review_run(request: Request, job_id: str, body: Review, key: Key, user: Admin):
    status, result = await _service(request).review(request_context(request, user), key, job_id, body.expected_revision, body.operation_key, body.resolution)
    return media_response(result, status)
