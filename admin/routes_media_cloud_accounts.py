"""Cloud account metadata: 115 uses CLOUD115_COOKIE, other drives use the Rapid credential store."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, Field, StringConstraints

from admin.media_workflows_http import ExpectedRevision, MediaAPIRoute, get_ready_runtime, media_response, request_context
from admin.media_workflows_models import Body, Revision
from admin.routes_base import get_admin_user
from api.responses import ApiResponse

router = APIRouter(prefix="/api/media/cloud-accounts", route_class=MediaAPIRoute, dependencies=[Depends(get_admin_user)])
RequestKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Identifier = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]
Provider = Literal["pan115", "quark", "uc", "cloud189"]


class CloudAccountCreate(Body):
    """No credential fields: the identity is probed with the provider's single credential source."""

    provider_id: Provider
    name: Name


class CloudAccountPatch(Revision):
    name: Name | None = None
    default_root_id: Identifier | None = None
    enabled: bool | None = None


class CloudAccountView(BaseModel):
    binding_id: str
    provider_id: Provider
    name: str
    credential_source: str = Field(description="settings:CLOUD115_COOKIE for 115, netdisk:<provider> for the Rapid credential store")
    default_root_id: str
    enabled: bool
    revision: int
    state: str
    credential_revision: int
    is_default: bool


class CloudAccountUsageItem(BaseModel):
    kind: str
    id: str
    name: str


class CloudAccountUsageView(BaseModel):
    items: list[CloudAccountUsageItem]


@router.get("", response_model=ApiResponse[list[CloudAccountView]])
async def list_accounts(request: Request):
    return media_response(await get_ready_runtime(request).cloud_accounts.list())


@router.get("/{binding_id}", response_model=ApiResponse[CloudAccountView])
async def get_account(request: Request, binding_id: str):
    return media_response(await get_ready_runtime(request).cloud_accounts.get(binding_id))


@router.post("", response_model=ApiResponse[CloudAccountView], status_code=201)
async def create_account(request: Request, body: CloudAccountCreate, key: RequestKey, user: str = Depends(get_admin_user)):
    status, result = await get_ready_runtime(request).cloud_accounts.create(request_context(request, user), key, body)
    return media_response(result, status)


@router.patch("/{binding_id}", response_model=ApiResponse[CloudAccountView])
async def update_account(request: Request, binding_id: str, body: CloudAccountPatch, key: RequestKey, user: str = Depends(get_admin_user)):
    status, result = await get_ready_runtime(request).cloud_accounts.update(request_context(request, user), key, binding_id, body)
    return media_response(result, status)


@router.post("/{binding_id}/verify", response_model=ApiResponse[CloudAccountView])
async def verify_account(request: Request, binding_id: str, body: Revision, key: RequestKey, user: str = Depends(get_admin_user)):
    status, result = await get_ready_runtime(request).cloud_accounts.verify(request_context(request, user), key, binding_id, body.expected_revision)
    return media_response(result, status)


@router.post("/{binding_id}/set-default", response_model=ApiResponse[CloudAccountView])
async def set_default(request: Request, binding_id: str, body: Revision, key: RequestKey, user: str = Depends(get_admin_user)):
    status, result = await get_ready_runtime(request).cloud_accounts.set_default(request_context(request, user), key, binding_id, body.expected_revision)
    return media_response(result, status)


@router.get("/{binding_id}/usage", response_model=ApiResponse[CloudAccountUsageView])
async def account_usage(request: Request, binding_id: str):
    return media_response(await get_ready_runtime(request).cloud_accounts.usage(binding_id))


@router.delete("/{binding_id}", response_model=ApiResponse[CloudAccountView])
async def delete_account(
    request: Request,
    binding_id: str,
    key: RequestKey,
    expected_revision: ExpectedRevision,
    force: Annotated[bool, Query(description="Delete even while tasks or playback grants still use this account")] = False,
    user: str = Depends(get_admin_user),
):
    status, result = await get_ready_runtime(request).cloud_accounts.delete(request_context(request, user), key, binding_id, expected_revision, force)
    return media_response(result, status)
