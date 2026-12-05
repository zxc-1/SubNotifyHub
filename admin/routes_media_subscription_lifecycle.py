"""Admin commands for subscription cleanup and scoped episode searches."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, Field, NonNegativeInt, PositiveInt

from admin.media_workflows_http import MediaAPIRoute, get_ready_runtime, media_response, request_context
from admin.media_workflows_models import Body, ReceiptView, Revision
from admin.routes_base import get_admin_user
from api.responses import ApiResponse

router = APIRouter(prefix="/api/media/subscriptions", route_class=MediaAPIRoute, dependencies=[Depends(get_admin_user)])
Admin = Annotated[str, Depends(get_admin_user)]
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)]


class CleanupRequest(Revision):
    cloud: bool | None = None
    strm: bool | None = None


class Confirm(Body):
    preview_id: str = Field(min_length=1)
    digest: str = Field(min_length=64, max_length=64)


class Preview(BaseModel):
    subscription_id: str
    preview_id: str
    digest: str
    revision: PositiveInt
    expires_at_ms: int
    actions: list[dict]
    reason: str


class RefetchScope(Body):
    seasons: list[NonNegativeInt] = Field(min_length=1, max_length=500)
    episodes: dict[str, Literal["all"] | Annotated[list[PositiveInt], Field(min_length=1, max_length=5000)]]


class Refetch(Revision):
    season: NonNegativeInt | None = None
    episode: PositiveInt | None = None
    seasons_episodes: RefetchScope | None = None


@router.post("/{subscription_id}/cleanup/previews", response_model=ApiResponse[Preview])
async def preview(request: Request, subscription_id: str, body: CleanupRequest, key: Key, user: Admin):
    runtime = get_ready_runtime(request)
    status, value = await runtime.subscription_lifecycle.preview(
        request_context(request, user), key, subscription_id, body.expected_revision, cloud=body.cloud, strm=body.strm
    )
    return media_response(Preview.model_validate(value), status)


@router.post("/{subscription_id}/cleanup/confirm", status_code=202, response_model=ApiResponse[ReceiptView])
async def confirm(request: Request, subscription_id: str, body: Confirm, key: Key, user: Admin):
    runtime = get_ready_runtime(request)
    status, value = await runtime.subscription_lifecycle.confirm(request_context(request, user), key, subscription_id, body.preview_id, body.digest)
    return media_response(ReceiptView.model_validate(value), status)


@router.post("/{subscription_id}/refetch", status_code=202, response_model=ApiResponse[ReceiptView])
async def refetch(request: Request, subscription_id: str, body: Refetch, key: Key, user: Admin):
    runtime = get_ready_runtime(request)
    status, value = await runtime.subscription_lifecycle.refetch(
        request_context(request, user),
        key,
        subscription_id,
        body.expected_revision,
        season=body.season,
        episode=body.episode,
        seasons_episodes=body.seasons_episodes.model_dump() if body.seasons_episodes else None,
    )
    return media_response(ReceiptView.model_validate(value), status)
