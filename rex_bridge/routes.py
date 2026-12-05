from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from core.logging import get_biz_logger, get_trace_id
from forward_bridge.route_dependencies import ensure_enabled

from .auth import RexBinding
from .models import RexSubscribePayload
from .service import RexService

router = APIRouter(dependencies=[Depends(ensure_enabled)])
log = get_biz_logger("rex_bridge")


def get_service(request: Request) -> RexService:
    return request.app.state.rex_service


async def require_session(service: Annotated[RexService, Depends(get_service)], authorization: Annotated[str | None, Header()] = None) -> RexBinding:
    return await service.authenticate(authorization)


@router.post("/api/v1/login/access-token")
async def login(request: Request, service: Annotated[RexService, Depends(get_service)]):
    return await service.login(request)


@router.get("/api/v1/subscribe/user/{username}")
async def subscriptions(
    username: str, principal: Annotated[RexBinding, Depends(require_session)], service: Annotated[RexService, Depends(get_service)], refresh: bool = False
):
    return await service.list_subscriptions(principal, username, refresh=refresh)


@router.get("/api/v1/subscribe/media/{mediaid}")
async def status(
    mediaid: str,
    service: Annotated[RexService, Depends(get_service)],
    principal: Annotated[RexBinding, Depends(require_session)],
    season: Annotated[int | None, Query(ge=0)] = None,
    refresh: bool = False,
):
    return await service.status(mediaid, season=season, refresh=refresh, principal=principal)


@router.post("/api/v1/subscribe")
@router.post("/api/v1/subscribe/", include_in_schema=False)
async def subscribe(
    payload: RexSubscribePayload,
    service: Annotated[RexService, Depends(get_service)],
    principal: Annotated[RexBinding, Depends(require_session)],
):
    return await service.subscribe(payload, principal=principal)


@router.delete("/api/v1/subscribe/media/{mediaid}")
async def unsubscribe(
    mediaid: str,
    service: Annotated[RexService, Depends(get_service)],
    principal: Annotated[RexBinding, Depends(require_session)],
    season: Annotated[int | None, Query(ge=0)] = None,
):
    return await service.unsubscribe(mediaid, season=season, principal=principal)


def register_error_handlers(app: FastAPI) -> None:
    def failure(status_code: int, message: str, *, code: str, data=None, headers=None):
        safe_headers = {key: value for key, value in (headers or {}).items() if key.lower() in {"www-authenticate", "retry-after", "x-trace-id"}}
        return JSONResponse(
            {"success": False, "message": message, "code": code, "trace_id": get_trace_id() or "", "data": data}, status_code=status_code, headers=safe_headers
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        message = exc.detail if isinstance(exc.detail, str) else "request rejected"
        return failure(exc.status_code, message, code=f"rex.http.{exc.status_code}", headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        errors = [{"loc": list(item["loc"]), "type": item["type"]} for item in exc.errors()]
        return failure(422, "invalid request", code="rex.validation", data={"errors": errors})

    @app.exception_handler(Exception)
    async def internal_error(request: Request, exc: Exception):
        log.fail("Rex 请求失败：请检查服务日志后重试。", error_type=type(exc).__name__)
        return failure(500, "internal server error", code="rex.internal")
