"""Authenticated subscription management for the shared media library."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, Field, PositiveInt, SecretStr, StringConstraints

from admin.media_artwork import with_artwork
from admin.media_workflows_http import ExpectedRevision, MediaAPIRoute, get_ready_runtime, media_response, request_context, with_event_cursor
from admin.media_workflows_models import Body, JobView, LivePage, Page, ReceiptView, Revision
from admin.routes_base import get_admin_user
from api.responses import ApiResponse
from application.usecases.media_workflows import LIBRARY_OWNER
from application.usecases.media_workflows.subscriptions import SubscriptionCreate, SubscriptionPolicy, SubscriptionSchedule
from domain.media_workflows.models import MediaActor
from services.media_workflows.config import OrganizationConfig, SubscriptionCleanupConfig, SubscriptionTarget
from services.media_workflows.library.parser import VIDEO_EXTENSIONS

router = APIRouter(prefix="/api/media", route_class=MediaAPIRoute, dependencies=[Depends(get_admin_user)], tags=["Media Subscriptions"])
Admin = Annotated[str, Depends(get_admin_user)]
RequestKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)]
Limit = Annotated[int, Query(ge=1, le=200)]
Lifecycle = Literal["active", "paused", "archived"]


class SubscriptionDefaultsView(BaseModel):
    revision: PositiveInt
    target: SubscriptionTarget | None
    policy: SubscriptionPolicy
    schedule: SubscriptionSchedule
    cleanup: SubscriptionCleanupConfig
    organization: OrganizationConfig


class SubscriptionRecommendation(BaseModel):
    id: PositiveInt
    media_type: Literal["movie", "tv"]
    title: str | None = None
    name: str | None = None
    original_title: str | None = None
    original_name: str | None = None
    release_date: str | None = None
    first_air_date: str | None = None
    overview: str | None = None
    poster_path: str | None = None
    backdrop_path: str | None = None
    vote_average: float | None = None
    poster_url: str | None = Field(None, description="poster_path served as a local /poster_cache/ URL, or the TMDB image URL when the cache is unavailable")
    backdrop_url: str | None = Field(None, description="backdrop_path, served the same way as poster_url")


class SubscriptionRecommendations(BaseModel):
    items: list[SubscriptionRecommendation]
    next_page: PositiveInt | None


class SubscriptionView(BaseModel):
    subscription_id: str
    owner_key: str
    created_by: str
    created_origin: str
    media_type: Literal["movie", "tv"]
    tmdb_id: int
    title: str
    display_name: str | None
    target: dict
    variant: str
    selection: dict
    policy: dict
    strm_profile_id: str | None
    lifecycle: Lifecycle
    completion: Literal["unknown", "incomplete", "complete"]
    revision: int
    schedule: dict
    latest_job_id: str | None
    latest_job_state: str | None = None
    last_run_at: str | None
    last_saved_at: str | None = None
    next_run_at: str | None
    last_outcome: str | None
    progress: dict[str, int | None]
    created_at: str
    updated_at: str
    effective_sources: list[str] = Field(default_factory=list)
    excluded_sources: list[dict] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    poster_url: str | None = Field(
        None, description="Poster: a local /poster_cache/ URL, or the TMDB image URL when the cache is unavailable; null until a run has read TMDB"
    )
    backdrop_url: str | None = Field(None, description="Backdrop, served the same way as poster_url")
    year: int | None = Field(None, description="First air or release year reported by TMDB; null until a run has read TMDB")


async def _subscription(request: Request, item: dict) -> SubscriptionView:
    return SubscriptionView.model_validate((await with_artwork(request, [item]))[0])


class CreateResult(BaseModel):
    subscription: SubscriptionView
    initial_job: ReceiptView | None


class Patch(Revision):
    title: str | None = None
    display_name: str | None = None
    target: dict | None = None
    variant: str | None = None
    selection: dict | None = None
    policy: dict | None = None
    schedule: dict | None = None
    strm_profile_id: str | None = None


class BatchRun(Body):
    scope: Literal["all_active"]


class BatchItem(Revision):
    subscription_id: Annotated[str, StringConstraints(min_length=1, max_length=256)]


class BatchEdit(Body):
    items: list[BatchItem] = Field(min_length=1, max_length=200)


class BatchUpdated(BaseModel):
    subscription_id: str
    status: Literal["updated"]
    revision: PositiveInt


class BatchRejected(BaseModel):
    subscription_id: str
    status: Literal["failed"]
    reason: str


class BatchEditResult(BaseModel):
    items: list[BatchUpdated | BatchRejected]


class BatchRunItem(BaseModel):
    subscription_id: str
    observed_revision: PositiveInt
    state: Literal["confirmed", "failed"] | None = None
    status: Literal["created", "reused", "skipped", "failed"] | None = None
    child_job_id: str | None = None
    reason: str | None = None


class BatchRunPage(BaseModel):
    items: list[BatchRunItem]
    next_cursor: int | None


class SubscriptionItemView(BaseModel):
    subscription_id: str
    season: int
    episode: int
    expected_air_at: str | None
    acquisition_state: Literal["wanted", "waiting", "verified", "unknown"]
    artifact_state: Literal["not_requested", "pending", "committed", "failed"]
    binding_id: str | None
    file_id: str | None
    artifact_id: str | None
    verified_at: str | None


class ManualSourceView(BaseModel):
    source_id: str
    resource_kind: Literal["share", "magnet"] | None
    provider_id: str | None
    enabled: bool | None
    revision: PositiveInt | None
    masked_ref: str | None
    validation_state: str | None
    reason: str | None
    checked_at: str | None
    next_check_at: str | None


class ManualSourcesView(BaseModel):
    items: list[ManualSourceView]
    revision: PositiveInt
    next_cursor: str | None


class ManualSourceChange(BaseModel):
    source: ManualSourceView | None
    revision: PositiveInt


class SourceAdd(Revision):
    url: Annotated[str, StringConstraints(min_length=1, max_length=8192)]
    password: SecretStr | None = None
    resource_kind: Literal["share", "magnet"] | None = None


class SourcePatch(Revision):
    url: Annotated[str, StringConstraints(min_length=1, max_length=8192)] | None = None
    password: SecretStr | None = None
    enabled: bool | None = None
    resource_kind: Literal["share", "magnet"] | None = None


def _commands(request: Request):
    return get_ready_runtime(request).subscription_commands


def _actor(user: str) -> MediaActor:
    return MediaActor(f"admin:{user}", True, frozenset({LIBRARY_OWNER}))


@router.get("/subscription-defaults", response_model=ApiResponse[SubscriptionDefaultsView])
async def subscription_defaults(request: Request, user: Admin):
    return media_response(SubscriptionDefaultsView.model_validate(await _commands(request).defaults(_actor(user))))


@router.get("/subscriptions", response_model=ApiResponse[LivePage[SubscriptionView]])
async def list_subscriptions(
    request: Request,
    user: Admin,
    title: str | None = None,
    lifecycle: Lifecycle | None = None,
    media_type: Literal["movie", "tv"] | None = None,
    binding_id: str | None = None,
    progress: Literal["complete", "incomplete"] | None = None,
    cursor: str | None = None,
    limit: Limit = 50,
):
    commands = _commands(request)
    page = await with_event_cursor(
        get_ready_runtime(request),
        lambda: commands.list(
            _actor(user),
            title=title,
            lifecycle=lifecycle,
            media_type=media_type,
            binding_id=binding_id,
            progress=progress,
            cursor=cursor,
            limit=limit,
        ),
    )
    return media_response(LivePage[SubscriptionView].model_validate({**page, "items": await with_artwork(request, page["items"])}))


@router.post("/subscriptions", response_model=ApiResponse[CreateResult], status_code=201)
async def create_subscription(request: Request, user: Admin, key: RequestKey, body: SubscriptionCreate):
    result = await _commands(request).create(_actor(user), body.model_dump(mode="json", exclude_unset=True), key, context=request_context(request, user))
    return media_response(CreateResult.model_validate({**result, "subscription": await _subscription(request, result["subscription"])}), 201)


@router.post("/subscriptions/batch-runs", response_model=ApiResponse[ReceiptView], status_code=202)
async def run_batch(request: Request, user: Admin, key: RequestKey, body: BatchRun):
    return media_response(await _commands(request).batch_run(_actor(user), key, context=request_context(request, user)), 202)


@router.get("/subscriptions/batch-runs/{batch_id}/items", response_model=ApiResponse[BatchRunPage])
async def read_batch(request: Request, user: Admin, batch_id: str, cursor: Annotated[int, Query(ge=-1)] = -1, limit: Limit = 50):
    page = await _commands(request).batch_items(_actor(user), batch_id, cursor=cursor, limit=limit)
    return media_response(BatchRunPage.model_validate(page).model_dump(exclude_unset=True))


@router.post("/subscriptions/batch-{action}", response_model=ApiResponse[BatchEditResult])
async def batch_edit(request: Request, user: Admin, key: RequestKey, action: Literal["pause", "resume", "archive"], body: BatchEdit):
    result = await _commands(request).batch_edit(_actor(user), action, [item.model_dump() for item in body.items], key, context=request_context(request, user))
    return media_response(BatchEditResult.model_validate(result))


@router.get("/subscriptions/discover/{collection}", response_model=ApiResponse[SubscriptionRecommendations])
async def discover_subscriptions(
    request: Request,
    user: Admin,
    collection: Literal["popular-movies", "popular-tv", "trending-mixed"],
    page: Annotated[int, Query(ge=1, le=500)] = 1,
):
    result = await get_ready_runtime(request).catalog.discover(collection, page)
    items = await with_artwork(request, result["items"], keep_paths=True)
    return media_response(SubscriptionRecommendations.model_validate({**result, "items": items}))


@router.get("/subscriptions/video-extensions", response_model=ApiResponse[list[str]])
async def subscription_video_extensions(request: Request, user: Admin):
    get_ready_runtime(request)
    return media_response(["." + extension for extension in sorted(VIDEO_EXTENSIONS)])


@router.get("/subscriptions/{subscription_id}", response_model=ApiResponse[SubscriptionView])
async def get_subscription(request: Request, user: Admin, subscription_id: str):
    return media_response(await _subscription(request, await _commands(request).get(_actor(user), subscription_id)))


@router.patch("/subscriptions/{subscription_id}", response_model=ApiResponse[SubscriptionView])
async def update_subscription(request: Request, user: Admin, key: RequestKey, subscription_id: str, body: Patch):
    result = await _commands(request).update(
        _actor(user),
        subscription_id,
        body.expected_revision,
        body.model_dump(exclude={"expected_revision"}, exclude_unset=True),
        key,
        context=request_context(request, user),
    )
    return media_response(await _subscription(request, result))


@router.delete("/subscriptions/{subscription_id}", response_model=ApiResponse[SubscriptionView])
async def archive_subscription(
    request: Request,
    user: Admin,
    key: RequestKey,
    subscription_id: str,
    expected_revision: ExpectedRevision,
):
    result = await _commands(request).archive(_actor(user), subscription_id, expected_revision, key, context=request_context(request, user))
    return media_response(await _subscription(request, result))


@router.post("/subscriptions/{subscription_id}/run", response_model=ApiResponse[ReceiptView], status_code=202)
async def run_subscription(request: Request, user: Admin, key: RequestKey, subscription_id: str, body: Revision):
    result = await _commands(request).run(_actor(user), subscription_id, body.expected_revision, key, context=request_context(request, user))
    return media_response(result, 202)


@router.post("/subscriptions/{subscription_id}/pause", response_model=ApiResponse[SubscriptionView])
async def pause_subscription(request: Request, user: Admin, key: RequestKey, subscription_id: str, body: Revision):
    result = await _commands(request).pause(_actor(user), subscription_id, body.expected_revision, key, context=request_context(request, user))
    return media_response(await _subscription(request, result))


@router.post("/subscriptions/{subscription_id}/resume", response_model=ApiResponse[SubscriptionView])
async def resume_subscription(request: Request, user: Admin, key: RequestKey, subscription_id: str, body: Revision):
    result = await _commands(request).resume(_actor(user), subscription_id, body.expected_revision, key, context=request_context(request, user))
    return media_response(await _subscription(request, result))


@router.get("/subscriptions/{subscription_id}/items", response_model=ApiResponse[Page[SubscriptionItemView]])
async def subscription_items(
    request: Request,
    user: Admin,
    subscription_id: str,
    season: int | None = None,
    acquisition_state: Literal["wanted", "waiting", "verified", "unknown"] | None = None,
    cursor: str | None = None,
    limit: Limit = 50,
):
    page = await _commands(request).items(_actor(user), subscription_id, season=season, acquisition_state=acquisition_state, cursor=cursor, limit=limit)
    return media_response(Page[SubscriptionItemView].model_validate(page).model_dump(exclude_unset=True))


@router.get("/subscriptions/{subscription_id}/runs", response_model=ApiResponse[Page[JobView]])
async def subscription_runs(request: Request, user: Admin, subscription_id: str, cursor: str | None = None, limit: Limit = 50):
    page = await _commands(request).runs(_actor(user), subscription_id, cursor=cursor, limit=limit)
    return media_response(Page[JobView].model_validate(page))


@router.get("/subscriptions/{subscription_id}/sources", response_model=ApiResponse[ManualSourcesView])
async def subscription_sources(request: Request, user: Admin, subscription_id: str):
    return media_response(ManualSourcesView.model_validate(await _commands(request).sources(_actor(user), subscription_id)))


@router.post("/subscriptions/{subscription_id}/sources", response_model=ApiResponse[ManualSourceChange])
async def add_source(request: Request, user: Admin, key: RequestKey, subscription_id: str, body: SourceAdd):
    result = await _commands(request).add_source(
        _actor(user),
        subscription_id,
        body.expected_revision,
        body.url,
        body.password.get_secret_value() if body.password else None,
        key,
        resource_kind=body.resource_kind,
        context=request_context(request, user),
    )
    return media_response(ManualSourceChange.model_validate(result))


@router.patch("/subscriptions/{subscription_id}/sources/{source_id}", response_model=ApiResponse[ManualSourceChange])
async def patch_source(request: Request, user: Admin, key: RequestKey, subscription_id: str, source_id: str, body: SourcePatch):
    patch = body.model_dump(exclude={"expected_revision", "password"}, exclude_unset=True)
    if "password" in body.model_fields_set:
        patch["password"] = body.password.get_secret_value() if body.password else None
    result = await _commands(request).update_source(
        _actor(user), subscription_id, body.expected_revision, source_id, patch, key, context=request_context(request, user)
    )
    return media_response(ManualSourceChange.model_validate(result))


@router.delete("/subscriptions/{subscription_id}/sources/{source_id}", response_model=ApiResponse[ManualSourceChange])
async def delete_source(
    request: Request,
    user: Admin,
    key: RequestKey,
    subscription_id: str,
    source_id: str,
    expected_revision: ExpectedRevision,
):
    result = await _commands(request).remove_source(_actor(user), subscription_id, expected_revision, source_id, key, context=request_context(request, user))
    return media_response(ManualSourceChange.model_validate(result))


@router.post("/subscriptions/{subscription_id}/sources/{source_id}/revalidate", response_model=ApiResponse[ReceiptView], status_code=202)
async def revalidate_source(request: Request, user: Admin, key: RequestKey, subscription_id: str, source_id: str, body: Revision):
    return media_response(
        await _commands(request).revalidate_source(
            _actor(user),
            subscription_id,
            body.expected_revision,
            source_id,
            key,
            context=request_context(request, user),
        ),
        202,
    )
