from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from admin.media_workflows_http import MediaAPIRoute, get_ready_runtime, media_response, request_context, state_filter, with_event_cursor
from admin.media_workflows_models import EventView, JobView, LivePage, NotApplied, Page, Priority, ReceiptView, Resume, Revision
from admin.routes_base import get_admin_user
from api.responses import ApiResponse
from application.usecases.media_workflows import LIBRARY_OWNER
from domain.media_workflows.errors import MediaWorkflowError
from domain.media_workflows.states import JOB_STATES
from services.media_workflows.jobs.event_stream import stream_events

router = APIRouter(prefix="/api/media", route_class=MediaAPIRoute, dependencies=[Depends(get_admin_user)])
RequestKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)]
Limit = Annotated[int, Query(ge=1, le=200)]
CursorId = Annotated[int, Query(ge=0, le=2**63 - 1)]


class ZombieCleanupInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stale_minutes: int = Field(default=30, ge=1, le=10080)


class ZombieCleanupResult(BaseModel):
    cleaned_count: int
    items: list[ReceiptView]
    has_more: bool


@router.post("/jobs/cleanup-zombies", response_model=ApiResponse[ZombieCleanupResult])
async def cleanup_zombies(request: Request, body: ZombieCleanupInput, key: RequestKey, user: str = Depends(get_admin_user)):
    runtime = get_ready_runtime(request)
    status, result = await runtime.job_commands.cleanup_zombies(request_context(request, user), key, body.stale_minutes)
    return media_response(ZombieCleanupResult.model_validate(result), status)


@router.get("/jobs", response_model=ApiResponse[LivePage[JobView]])
async def jobs(
    request: Request,
    view: Literal["created", "queue", "delayed", "history"] = "created",
    kind: str | None = None,
    state: Annotated[str | None, Query(description="One state or several, comma-separated")] = None,
    subject_ref: str | None = None,
    origin: str | None = None,
    trace_id: str | None = None,
    q: Annotated[
        str | None,
        Query(
            min_length=1,
            max_length=200,
            description="Only with view=history: case-insensitive substring of task_name, or an exact job_id; next_cursor stays bound to it",
        ),
    ] = None,
    limit: Limit = 50,
    cursor: str | None = None,
):
    runtime = get_ready_runtime(request)
    states = state_filter(state, JOB_STATES)
    page = await with_event_cursor(
        runtime,
        lambda: runtime.jobs.list(
            owner_key=LIBRARY_OWNER,
            view=view,
            kind=kind,
            state=states,
            subject_ref=subject_ref,
            origin=origin,
            trace_id=trace_id,
            q=q,
            limit=limit,
            cursor=cursor,
        ),
    )
    return media_response(LivePage[JobView].model_validate(page))


@router.get("/jobs/{job_id}", response_model=ApiResponse[JobView])
async def job(request: Request, job_id: str):
    return media_response(JobView.model_validate(await get_ready_runtime(request).jobs.get(job_id, owner_key=LIBRARY_OWNER)))


@router.get("/jobs/{job_id}/events", response_model=ApiResponse[Page[EventView]])
async def job_events(
    request: Request,
    job_id: str,
    after_event_id: CursorId | None = None,
    limit: Limit = 50,
    level: Literal["INFO", "WARNING", "ERROR"] | None = None,
    step_key: str | None = None,
    attempt_no: Annotated[int, Query(ge=1)] | None = None,
    code: str | None = None,
    event_type: str | None = None,
):
    runtime = get_ready_runtime(request)
    await runtime.jobs.get(job_id, owner_key=LIBRARY_OWNER)
    rows = await runtime.events.list(
        after_event_id=after_event_id,
        limit=limit + 1,
        owner_key=LIBRARY_OWNER,
        job_id=job_id,
        level=level,
        step_key=step_key,
        attempt_no=attempt_no,
        code=code,
        event_type=event_type,
    )
    cursor = str(rows[limit - 1]["event_id"]) if len(rows) > limit else None
    return media_response(Page[EventView](items=rows[:limit], next_cursor=cursor))


async def _action(request, user, job_id, key, name, body):
    runtime = get_ready_runtime(request)
    status, result = await runtime.job_commands.update(request_context(request, user), key, name, job_id, body.model_dump(exclude_none=True))
    return media_response(ReceiptView.model_validate(result), status)


@router.post("/jobs/{job_id}/cancel", response_model=ApiResponse[ReceiptView], status_code=202)
async def cancel_job(request: Request, job_id: str, body: Revision, key: RequestKey, user: str = Depends(get_admin_user)):
    return await _action(request, user, job_id, key, "cancel", body)


@router.post("/jobs/{job_id}/retry", response_model=ApiResponse[ReceiptView], status_code=202)
async def retry_job(request: Request, job_id: str, body: Revision, key: RequestKey, user: str = Depends(get_admin_user)):
    return await _action(request, user, job_id, key, "retry", body)


@router.post("/jobs/{job_id}/resume", response_model=ApiResponse[ReceiptView], status_code=202)
async def resume_job(request: Request, job_id: str, body: Resume, key: RequestKey, user: str = Depends(get_admin_user)):
    return await _action(request, user, job_id, key, "resume", body)


@router.patch("/jobs/{job_id}/priority", response_model=ApiResponse[ReceiptView])
async def reprioritize_job(request: Request, job_id: str, body: Priority, key: RequestKey, user: str = Depends(get_admin_user)):
    return await _action(request, user, job_id, key, "priority", body)


@router.post(
    "/jobs/{job_id}/recheck",
    response_model=ApiResponse[ReceiptView],
    status_code=202,
    description="Check the job's unknown operation outcomes now instead of at its next automatic check (actions.recheck).",
)
async def recheck_job(request: Request, job_id: str, body: Revision, key: RequestKey, user: str = Depends(get_admin_user)):
    return await _action(request, user, job_id, key, "recheck", body)


@router.post(
    "/jobs/{job_id}/mark-not-applied",
    response_model=ApiResponse[ReceiptView],
    status_code=202,
    description=(
        "Record that the job's unknown operations did not take effect (actions.mark_not_applied). The job ends cancelled "
        "with MANUALLY_NOT_APPLIED and its paths are free again; if an operation did land after all, later runs find it in the cloud."
    ),
)
async def mark_not_applied(request: Request, job_id: str, body: NotApplied, key: RequestKey, user: str = Depends(get_admin_user)):
    return await _action(request, user, job_id, key, "mark_not_applied", body)


@router.get(
    "/events",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": (
                "Server-sent events. Without a cursor the stream starts after the latest committed event; "
                "pass a list response's event_cursor as after_event_id to continue from that list. "
                "Reconnect with Last-Event-ID and the same filters."
            ),
            "content": {
                "text/event-stream": {
                    "schema": {"type": "string"},
                    "x-event-payload-schema": {"$ref": "#/components/schemas/EventView"},
                },
            },
            "headers": {
                "Cache-Control": {"description": "Stream responses are not stored.", "schema": {"type": "string", "const": "no-store"}},
                "X-Accel-Buffering": {"description": "Disable reverse proxy buffering.", "schema": {"type": "string", "const": "no"}},
            },
        },
    },
)
async def events(
    request: Request,
    user: str = Depends(get_admin_user),
    job_id: str | None = None,
    subscription_id: str | None = None,
    after_event_id: CursorId | None = None,
    last_event_id: Annotated[int | None, Header(alias="Last-Event-ID", ge=0, le=2**63 - 1)] = None,
    level: Literal["INFO", "WARNING", "ERROR"] | None = None,
    code: str | None = None,
    event_type: str | None = None,
):
    runtime = get_ready_runtime(request)
    if job_id:
        await runtime.jobs.get(job_id, owner_key=LIBRARY_OWNER)
    if last_event_id is not None and after_event_id is not None and last_event_id != after_event_id:
        raise MediaWorkflowError("VALIDATION_ERROR", "请求包含不同的事件游标")
    cursor = last_event_id if last_event_id is not None else after_event_id
    if cursor is None:
        # A first connection follows new events only; lists carry event_cursor for catching up.
        cursor = await runtime.events.latest_id()
    elif cursor < await runtime.events.watermark():
        raise MediaWorkflowError("EVENT_CURSOR_EXPIRED", "事件已过保留期，请重新加载列表")
    filters = {"owner_key": LIBRARY_OWNER, "job_id": job_id, "subscription_id": subscription_id, "level": level, "code": code, "event_type": event_type}

    async def authorized():
        if await request.is_disconnected():
            return False
        try:
            return (await run_in_threadpool(get_admin_user, request)) == user
        except HTTPException:
            return False

    return StreamingResponse(
        stream_events(runtime.events, after_event_id=cursor, filters=filters, authorized=authorized),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
