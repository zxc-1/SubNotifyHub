"""Local-admin OAuth account management for HDHive."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, ConfigDict, Field

from admin.media_workflows_http import MediaAPIRoute, get_ready_runtime, media_response
from admin.routes_base import get_admin_user
from api.responses import ApiResponse
from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.stores.events import timestamp


class _PrivateRoute(MediaAPIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request):
            response = await handler(request)
            response.headers["Cache-Control"] = "no-store"
            return response

        return handle


router = APIRouter(prefix="/api/media/search/re0", route_class=_PrivateRoute, dependencies=[Depends(get_admin_user)])
User = Annotated[str, Depends(get_admin_user)]
RequestKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=256)]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    expected_revision: Annotated[int, Field(ge=1)]


class _Re0Confirm(_Request):
    challenge_id: Annotated[str, Field(min_length=1, max_length=96)]
    code: Annotated[str, Field(min_length=1, max_length=1024, repr=False)]
    state: Annotated[str, Field(min_length=1, max_length=128, repr=False)]


class _Account(BaseModel):
    state: Literal["unconfigured", "disconnected", "authorizing", "ready", "reauth_required", "error"]
    account_revision: int
    account_generation: int
    masked_identity: str | None
    scopes: list[str]
    expires_at: str | None
    reason: str | None


class _Authorization(BaseModel):
    challenge_id: str
    challenge_revision: int
    authorization_url: str
    expires_at: str


class _Disconnect(_Account):
    remote_revocation: Literal["not_requested"]


def _account(request: Request):
    service = getattr(get_ready_runtime(request), "re0_account", None)
    if service is None:
        raise MediaWorkflowError("MEDIA_RUNTIME_UNAVAILABLE", "HDHive OAuth account service is unavailable")
    return service


def _dates(payload):
    return payload | {"expires_at": timestamp(payload["expires_at_ms"])}


@router.get("/account", response_model=ApiResponse[_Account])
async def account(request: Request):
    return media_response(_Account.model_validate(_dates(await _account(request).status())))


@router.post("/authorize", response_model=ApiResponse[_Authorization], status_code=202)
async def authorize(request: Request, payload: _Request, key: RequestKey, user: User):
    result = await _account(request).authorize(f"admin:{user}", key, payload.expected_revision)
    return media_response(_Authorization.model_validate(_dates(result)), 202)


@router.post("/confirm", response_model=ApiResponse[_Account])
async def confirm(request: Request, payload: _Re0Confirm, key: RequestKey, user: User):
    result = await _account(request).confirm(f"admin:{user}", key, payload.challenge_id, payload.expected_revision, payload.code, payload.state)
    return media_response(_Account.model_validate(_dates(result)))


@router.post("/disconnect", response_model=ApiResponse[_Disconnect])
async def disconnect(request: Request, payload: _Request, key: RequestKey, user: User):
    result = await _account(request).disconnect(f"admin:{user}", key, payload.expected_revision)
    return media_response(_Disconnect.model_validate(_dates(result)))
