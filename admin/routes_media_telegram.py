"""Local-admin Telegram user account API."""

from base64 import b64encode
from collections.abc import Callable
from datetime import UTC, datetime
from io import BytesIO
from typing import Annotated, Literal

import qrcode
from fastapi import APIRouter, Depends, Header, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints

from admin.media_workflows_http import MediaAPIRoute, get_ready_runtime
from admin.routes_base import get_admin_user
from api.responses import ApiResponse
from core.logging import get_trace_id
from domain.media_workflows.errors import MediaWorkflowError
from services.media_workflows.search.telegram_sessions import TelegramSessionService


def _trace(request: Request) -> str | None:
    return getattr(request.state, "trace_id", None) or get_trace_id() or None


class _TelegramRoute(MediaAPIRoute):
    def get_route_handler(self) -> Callable:
        handler = super().get_route_handler()

        async def execute(request: Request) -> Response:
            response = await handler(request)
            response.headers["Cache-Control"] = "no-store"
            if trace := _trace(request):
                response.headers["X-Trace-Id"] = trace
            return response

        return execute


router = APIRouter(prefix="/search/telegram", route_class=_TelegramRoute, dependencies=[Depends(get_admin_user)], tags=["Media Telegram"])


class _Mutation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    expected_revision: Annotated[int, Field(ge=1)]


class _Start(_Mutation):
    replace: bool = False


class _Phone(_Start):
    phone: Annotated[str, Field(pattern=r"^\+[1-9][0-9]{6,14}$")]


class _TelegramConfirm(_Mutation):
    challenge_id: Annotated[str, Field(min_length=1, max_length=100)]
    code: Annotated[SecretStr, Field(min_length=1, max_length=64)]


class _Password(_Mutation):
    password: Annotated[SecretStr, Field(min_length=1, max_length=1024)]


class _Session(BaseModel):
    state: Literal["unconfigured", "disconnected", "ready", "revoked", "error"]
    masked_identity: str | None
    session_revision: int
    reason: str | None
    retry_at: str | None
    login_methods: list[Literal["qr", "phone"]]


class _Challenge(BaseModel):
    challenge_id: str
    method: Literal["qr", "phone"]
    state: Literal["preparing", "pending_scan", "code_required", "password_required", "succeeded", "expired", "cancelled", "failed"]
    revision: int
    expires_at: str
    reason: str | None
    retry_at: str | None


class _QrChallenge(_Challenge):
    qr_uri: str | None = None
    qr_code: str | None = Field(default=None, repr=False, description="Scannable PNG data URI while the login challenge is pending.")


class _Logout(BaseModel):
    state: Literal["disconnected"]
    session_revision: int
    remote_logout_state: Literal["confirmed", "unknown", "not_applicable"]


class _Channel(BaseModel):
    channel_id: str
    name: str
    username: str | None


class _Channels(BaseModel):
    items: list[_Channel]
    next_cursor: str | None
    total: int | None


class _Access(BaseModel):
    accessible: bool
    reason: str | None
    session_revision: int


def _sessions(request: Request) -> TelegramSessionService:
    get_ready_runtime(request)
    service = getattr(request.app.state, "media_telegram", None)
    if service is None:
        raise MediaWorkflowError("MEDIA_RUNTIME_UNAVAILABLE", "Media Telegram account management is unavailable")
    return service


def _actor(user: Annotated[str, Depends(get_admin_user)]) -> str:
    return f"admin:{user}"


def _iso(milliseconds: int) -> str:
    return datetime.fromtimestamp(milliseconds / 1000, UTC).isoformat().replace("+00:00", "Z")


def _response(request: Request, data: dict, model: type[BaseModel]) -> ApiResponse:
    payload = dict(data)
    for key in ("expires_at", "retry_at"):
        if key + "_ms" in payload:
            milliseconds = payload.pop(key + "_ms")
            payload[key] = _iso(milliseconds) if milliseconds is not None else None
    return ApiResponse(
        success=True, error=None, data=model.model_validate(payload), trace_id=_trace(request), timestamp=_iso(int(datetime.now(UTC).timestamp() * 1000))
    )


Actor = Annotated[str, Depends(_actor)]
Sessions = Annotated[TelegramSessionService, Depends(_sessions)]
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=200)]
ChallengeId = Annotated[str, StringConstraints(min_length=1, max_length=100)]


@router.get("/session", response_model=ApiResponse[_Session])
async def session_status(request: Request, actor: Actor, sessions: Sessions):
    return _response(request, await sessions.status(), _Session)


@router.post("/qr-login", response_model=ApiResponse[_QrChallenge], status_code=202, response_model_exclude_unset=True)
async def qr_login(request: Request, body: _Start, actor: Actor, sessions: Sessions, key: IdempotencyKey):
    challenge = await sessions.start_qr(actor, key, body.expected_revision, replace=body.replace)
    if uri := challenge.get("qr_uri"):
        image = BytesIO()
        qrcode.make(uri, error_correction=qrcode.constants.ERROR_CORRECT_L).save(image, format="PNG")
        challenge["qr_code"] = "data:image/png;base64," + b64encode(image.getvalue()).decode("ascii")
    return _response(request, challenge, _QrChallenge)


@router.post("/login", response_model=ApiResponse[_Challenge], status_code=202)
async def phone_login(request: Request, body: _Phone, actor: Actor, sessions: Sessions, key: IdempotencyKey):
    return _response(request, await sessions.start_phone(actor, key, body.expected_revision, body.phone, replace=body.replace), _Challenge)


@router.get("/challenges/{challenge_id}", response_model=ApiResponse[_Challenge])
async def challenge_status(request: Request, challenge_id: ChallengeId, actor: Actor, sessions: Sessions):
    return _response(request, await sessions.challenge_status(actor, challenge_id), _Challenge)


@router.post("/challenges/{challenge_id}/cancel", response_model=ApiResponse[_Challenge])
async def cancel_challenge(request: Request, challenge_id: ChallengeId, body: _Mutation, actor: Actor, sessions: Sessions, key: IdempotencyKey):
    return _response(request, await sessions.cancel_challenge(actor, key, challenge_id, body.expected_revision), _Challenge)


@router.post("/confirm", response_model=ApiResponse[_Challenge])
async def confirm_code(request: Request, body: _TelegramConfirm, actor: Actor, sessions: Sessions, key: IdempotencyKey):
    return _response(request, await sessions.confirm_code(actor, key, body.challenge_id, body.expected_revision, body.code.get_secret_value()), _Challenge)


@router.post("/challenges/{challenge_id}/password", response_model=ApiResponse[_Challenge])
async def confirm_password(request: Request, challenge_id: ChallengeId, body: _Password, actor: Actor, sessions: Sessions, key: IdempotencyKey):
    return _response(request, await sessions.confirm_password(actor, key, challenge_id, body.expected_revision, body.password.get_secret_value()), _Challenge)


@router.post("/logout", response_model=ApiResponse[_Logout])
async def logout(request: Request, body: _Mutation, actor: Actor, sessions: Sessions, key: IdempotencyKey):
    return _response(request, await sessions.logout(actor, key, body.expected_revision), _Logout)


@router.get("/channels", response_model=ApiResponse[_Channels])
async def channels(
    request: Request,
    actor: Actor,
    sessions: Sessions,
    cursor: Annotated[str | None, Query(max_length=256)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
):
    return _response(request, await sessions.list_channels(cursor, limit), _Channels)


@router.get("/channel-access", response_model=ApiResponse[_Access])
async def channel_access(
    request: Request,
    actor: Actor,
    sessions: Sessions,
    channel_id: Annotated[str, Query(pattern=r"^(?:@?[A-Za-z0-9_]+|-[0-9]+)$", max_length=128)],
):
    return _response(request, await sessions.check_access(channel_id), _Access)
