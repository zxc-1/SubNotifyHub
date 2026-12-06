"""Independent task-center pages for native media, Rapid, and dedup."""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, Field, StringConstraints, TypeAdapter

from admin.media_workflows_http import MediaAPIRoute, get_ready_runtime, media_response, request_context, state_filter, with_event_cursor
from admin.media_workflows_models import EVENT_CURSOR_DESCRIPTION, Body, JobView, ReceiptView
from admin.routes_base import get_admin_user
from api.responses import ApiResponse

router = APIRouter(prefix="/api/media", route_class=MediaAPIRoute, dependencies=[Depends(get_admin_user)])
Engine = Literal["media", "rapid", "dedup"]
View = Literal["created", "queue", "delayed", "history"]
Limit = Annotated[int, Query(ge=1, le=200)]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)]
StateQuery = Annotated[str | None, Query(description="One state or several, comma-separated, in the engine's own state names")]


class TaskVersion(Body):
    expected_version: Annotated[str, StringConstraints(min_length=1, max_length=512)]


class TaskCenterActions(BaseModel):
    cancel: bool
    retry: bool


class MediaTaskActions(TaskCenterActions):
    resume: bool
    reprioritize: bool
    recheck: bool = Field(description="POST /api/media/jobs/{job_id}/recheck checks the job's unknown operation outcomes now")
    mark_not_applied: bool = Field(description="POST /api/media/jobs/{job_id}/mark-not-applied records that they did not take effect")


class TaskCenterMediaJob(JobView):
    engine: Literal["media"]
    task_id: str
    native_state: str
    version: str
    actions: MediaTaskActions
    owner_key: str
    config_revision: int
    created_at_ms: int
    updated_at_ms: int
    available_at_ms: int
    started_at_ms: int | None
    finished_at_ms: int | None


class ExternalTask(BaseModel):
    task_id: str
    native_state: str
    version: str
    actions: TaskCenterActions


class TaskCenterRapidTask(ExternalTask):
    engine: Literal["rapid"]
    display_name: str | None = Field(description="File name the rapid task recorded; null when it only recorded a share link")
    provider: str
    created_at: datetime
    updated_at: datetime
    progress_bytes: int
    total_bytes: int
    error_code: str | None


class TaskCenterDedupTask(ExternalTask):
    engine: Literal["dedup"]
    created_at: str | None
    started_at: str | None
    completed_at: str | None
    progress: float
    scanned_count: int
    total_count: int


class TaskCenterWarning(BaseModel):
    engine: Engine
    code: Literal["ENGINE_UNAVAILABLE"]


class AvailableTasks[T](BaseModel):
    available: Literal[True]
    next_cursor: str | None
    total: int | None
    items: list[T]


class CursorTasks[T](AvailableTasks[T]):
    pagination: Literal["cursor"]


class DedupTasks(AvailableTasks[TaskCenterDedupTask]):
    pagination: Literal["offset"]


class UnavailableTasks(BaseModel):
    available: Literal[False]
    next_cursor: None
    total: None
    items: tuple[()]
    warnings: list[TaskCenterWarning]


class TaskCenterSummary(BaseModel):
    media: CursorTasks[TaskCenterMediaJob] | UnavailableTasks
    rapid: CursorTasks[TaskCenterRapidTask] | UnavailableTasks
    dedup: DedupTasks | UnavailableTasks
    warnings: list[TaskCenterWarning]
    event_cursor: int = Field(ge=0, description=EVENT_CURSOR_DESCRIPTION)


class MediaTaskActionReceipt(ReceiptView):
    engine: Literal["media"]


class RapidRetryReceipt(BaseModel):
    engine: Literal["rapid"]
    task_id: str
    status: Literal["pending"]
    error_code: str | None


class DedupCancelReceipt(BaseModel):
    engine: Literal["dedup"]
    task_id: str
    cancelled: Literal[True]


TaskCenterPage = CursorTasks[TaskCenterMediaJob] | CursorTasks[TaskCenterRapidTask] | DedupTasks | UnavailableTasks
TaskCenterDetail = TaskCenterMediaJob | TaskCenterRapidTask | TaskCenterDedupTask
TaskCenterReceipt = MediaTaskActionReceipt | TaskCenterRapidTask | RapidRetryReceipt | DedupCancelReceipt
_page = TypeAdapter(TaskCenterPage)
_detail = TypeAdapter(TaskCenterDetail)
_receipt = TypeAdapter(TaskCenterReceipt)


@router.get("/task-center", response_model=ApiResponse[TaskCenterSummary])
async def task_center(request: Request, limit: Limit = 50, state: StateQuery = None):
    runtime = get_ready_runtime(request)
    states = state_filter(state)
    data = await with_event_cursor(runtime, lambda: runtime.task_center.summary({"limit": limit, "state": states}))
    TaskCenterSummary.model_validate(data)
    return media_response(data)


@router.get("/task-center/{engine}", response_model=ApiResponse[TaskCenterPage])
async def task_center_engine(
    request: Request,
    engine: Engine,
    limit: Limit = 50,
    cursor: str | None = None,
    state: StateQuery = None,
    view: View = "created",
    kind: str | None = None,
    query: str | None = None,
    origin: str | None = None,
):
    filters = {"limit": limit, "cursor": cursor, "state": state_filter(state), "view": view, "kind": kind, "query": query, "origin": origin}
    data = await get_ready_runtime(request).task_center.list(engine, filters)
    _page.validate_python(data)
    return media_response(data)


@router.get("/task-center/{engine}/{task_id}", response_model=ApiResponse[TaskCenterDetail])
async def task_center_detail(request: Request, engine: Engine, task_id: str):
    data = await get_ready_runtime(request).task_center.get(engine, task_id)
    _detail.validate_python(data)
    return media_response(data)


@router.post("/task-center/{engine}/{task_id}/{action}", response_model=ApiResponse[TaskCenterReceipt])
async def update_task_center(
    request: Request,
    engine: Engine,
    task_id: str,
    action: Literal["cancel", "retry"],
    body: TaskVersion,
    key: IdempotencyKey,
    user: str = Depends(get_admin_user),
):
    data = await get_ready_runtime(request).task_center.action(
        engine,
        task_id,
        action,
        body.expected_version,
        context=request_context(request, user),
        key=key,
    )
    _receipt.validate_python(data)
    return media_response(data)
