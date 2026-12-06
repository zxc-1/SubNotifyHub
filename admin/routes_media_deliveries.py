"""Read durable channel receipts, retry a confirmed unsent delivery, and resend an uncertain one on request."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel

from admin.media_workflows_http import MediaAPIRoute, get_ready_runtime, media_response, request_context, with_event_cursor
from admin.media_workflows_models import DeliveryReceipt, DeliverySummary, LivePage, Revision
from admin.routes_base import get_admin_user
from api.responses import ApiResponse
from application.usecases.media_workflows import LIBRARY_OWNER

router = APIRouter(prefix="/api/media", route_class=MediaAPIRoute, dependencies=[Depends(get_admin_user)])


class DeliveryPartView(BaseModel):
    part_id: str
    channel: str
    state: str
    message_id: str | int | None = None
    code: str | None = None
    retryable: bool


class DeliveryView(DeliverySummary):
    source_event_id: int
    job_id: str | None
    subscription_id: str | None
    kind: str
    attempt_count: int
    channels: list[str]
    parts: list[DeliveryPartView]
    error: dict[str, str] | None
    created_at: str


@router.get("/deliveries", response_model=ApiResponse[LivePage[DeliveryView]])
async def deliveries(
    request: Request,
    job_id: str | None = None,
    subscription_id: str | None = None,
    state: str | None = None,
    kind: Literal["notify", "emby.refresh"] | None = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
):
    runtime = get_ready_runtime(request)
    page = await with_event_cursor(
        runtime,
        lambda: runtime.outbox.list(
            LIBRARY_OWNER,
            job_id=job_id,
            subscription_id=subscription_id,
            state=state,
            kind=kind,
            cursor=cursor,
            limit=limit,
        ),
    )
    return media_response(LivePage[DeliveryView].model_validate(page))


@router.get("/deliveries/{event_id}", response_model=ApiResponse[DeliveryView])
async def delivery(request: Request, event_id: str):
    return media_response(DeliveryView.model_validate(await get_ready_runtime(request).outbox.get(event_id, LIBRARY_OWNER)))


@router.post("/deliveries/{event_id}/retry", response_model=ApiResponse[DeliveryReceipt], status_code=202)
async def retry_delivery(
    request: Request,
    event_id: str,
    body: Revision,
    key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)],
    user: str = Depends(get_admin_user),
):
    status, result = await get_ready_runtime(request).delivery_commands.retry(
        request_context(request, user),
        key,
        event_id,
        body.expected_revision,
    )
    return media_response(DeliveryReceipt.model_validate(result), status)


@router.post("/deliveries/{event_id}/resend", response_model=ApiResponse[DeliveryReceipt], status_code=202)
async def resend_delivery(
    request: Request,
    event_id: str,
    body: Revision,
    key: Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)],
    user: str = Depends(get_admin_user),
):
    """Send again the parts whose outcome is unknown. A part that did arrive appears twice."""
    status, result = await get_ready_runtime(request).delivery_commands.resend(
        request_context(request, user),
        key,
        event_id,
        body.expected_revision,
    )
    return media_response(DeliveryReceipt.model_validate(result), status)
