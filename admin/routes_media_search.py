"""Admin search source management and frozen result contracts."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from admin.media_workflows_http import MediaAPIRoute, get_ready_runtime, media_response, request_context
from admin.routes_base import get_admin_user
from api.responses import ApiResponse
from domain.media_workflows.errors import MediaWorkflowError

router = APIRouter(prefix="/api/media", route_class=MediaAPIRoute, dependencies=[Depends(get_admin_user)])
RequestKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)]
User = Annotated[str, Depends(get_admin_user)]
Decision = Literal["accepted", "rejected", "review", "unavailable"]
Kind = Literal["share", "magnet", "unknown"]
CredentialSource = Literal["tg_private", "dian115", "re0"]


class _Revision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    expected_revision: Annotated[int, Field(ge=1)]


class _ProxyAuth(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    username: Annotated[str, Field(min_length=1, max_length=512, repr=False)]
    password: Annotated[str, Field(min_length=1, max_length=512, repr=False)]


class _CredentialFields(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    api_hash: Annotated[str | None, Field(max_length=128, repr=False)] = None
    api_key: Annotated[str | None, Field(max_length=1024, repr=False)] = None
    app_secret: Annotated[str | None, Field(max_length=1024, repr=False)] = None
    proxy_auth: _ProxyAuth | None = None


class _CredentialBody(_Revision):
    secret: Annotated[_CredentialFields, Field(repr=False)]


class _RevokeBody(_Revision):
    secret_ref: Annotated[str, Field(min_length=1, max_length=256)]


class _CredentialResponse(BaseModel):
    revision: int
    configured: bool


class _Source(BaseModel):
    id: str
    in_plan: bool
    enabled: bool
    order: int | None
    available: bool
    reason: str | None
    resource_kinds: list[Kind]
    supports_keywords: bool
    supports_tmdb_id: bool
    supports_pagination: bool
    credentials_required: bool
    unlock_ready: bool
    actions: list[str]
    access_mode: Literal["api", "web", "telegram_bot"] | None = None
    user_entry_url: str | None = None


class _Page[T](BaseModel):
    items: list[T]
    next_cursor: str | None
    total: int | None


class _Provenance(BaseModel):
    source_id: str
    query: str | None
    channel_id: str | None
    message_id: str | None
    page: int | None
    published_at_ms: int | None
    upstream_source: str | None = None


class _SearchEpisode(BaseModel):
    media_type: str
    tmdb_id: int
    season: int
    episode: int


class _Media(BaseModel):
    title: str
    year: int | None
    episodes: list[_SearchEpisode]
    quality: dict[str, str]


class _Quality(BaseModel):
    allowed: bool
    reason_codes: list[str]
    rank_components: dict[str, int | float | None]
    policy_revision: int


class _Candidate(BaseModel):
    candidate_id: str
    resource_kind: Kind
    provider_id: str | None
    acquisition_mode: str | None
    source_hint: str | None
    provenance: list[_Provenance]
    media: _Media
    access_state: Literal["ready", "locked", "unsupported"]
    decision: Decision
    reason_code: str | None
    estimated_unlock_cost: int | None
    secret_configured: bool
    verification_stage: Literal["post_download", "pre_transfer"] | None
    quality_decision: _Quality


class _Outcome(BaseModel):
    source_id: str
    status: Literal["success", "partial", "failed", "skipped", "not_configured", "unsupported"]
    requests: int
    pages: int
    hits_count: int
    truncated: bool
    error_code: str | None
    retry_at: str | None
    channel_errors: dict[str, str]
    user_entry_url: str | None = None


class _Summary(BaseModel):
    complete: bool
    job_state: str
    search_status: Literal["success", "partial", "failed", "not_configured", "unsupported"] | None
    selection_status: Literal["pending", "complete", "partial", "failed"]
    effective_sources: list[str]
    policy_revision: int | None
    enable_rapid: bool
    source_outcomes: list[_Outcome]
    counts: dict[str, int]
    truncated: bool
    expires_at: str | None


class _JobReceipt(BaseModel):
    job_id: str
    state: str
    attempt_no: int
    revision: int
    created: bool


def _service(request: Request):
    search = getattr(get_ready_runtime(request), "search", None)
    if search is None:
        raise MediaWorkflowError("MEDIA_RUNTIME_UNAVAILABLE", "Native search is unavailable")
    return search


@router.get("/search/sources", response_model=ApiResponse[_Page[_Source]])
async def sources(request: Request):
    return media_response(_Page[_Source].model_validate(await _service(request).sources(check_unlock=True)))


@router.post("/search/credentials/{source_id}", response_model=ApiResponse[_CredentialResponse])
async def credential(request: Request, source_id: CredentialSource, payload: _CredentialBody, key: RequestKey, user: User):
    status, value = await _service(request).credential(
        request_context(request, user),
        key,
        source_id,
        payload.expected_revision,
        payload.secret.model_dump(exclude_unset=True),
    )
    return media_response(_CredentialResponse.model_validate(value), status)


@router.post("/search/credentials/{source_id}/revoke", response_model=ApiResponse[_CredentialResponse])
async def revoke(request: Request, source_id: CredentialSource, payload: _RevokeBody, key: RequestKey, user: User):
    status, value = await _service(request).revoke(request_context(request, user), key, source_id, payload.expected_revision, payload.secret_ref)
    return media_response(_CredentialResponse.model_validate(value), status)


@router.post("/subscriptions/{subscription_id}/search", response_model=ApiResponse[_JobReceipt], status_code=202)
async def preview(request: Request, subscription_id: str, payload: _Revision, key: RequestKey, user: User):
    status, value = await _service(request).preview(request_context(request, user), key, subscription_id, payload.expected_revision)
    return media_response(_JobReceipt.model_validate(value), status)


@router.get("/search-results/{job_id}", response_model=ApiResponse[_Summary])
async def search_result(request: Request, job_id: str):
    return media_response(_Summary.model_validate(await _service(request).get_result(job_id)))


@router.get("/search-results/{job_id}/candidates", response_model=ApiResponse[_Page[_Candidate]])
async def candidates(
    request: Request,
    job_id: str,
    decision: Decision | None = None,
    resource_kind: Kind | None = None,
    cursor: Annotated[str | None, Query(max_length=128)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
):
    result = await _service(request).list_candidates(job_id, limit=limit, cursor=cursor, decision=decision, resource_kind=resource_kind)
    return media_response(_Page[_Candidate].model_validate(result))
