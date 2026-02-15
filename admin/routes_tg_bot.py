"""Admin routes: TG Bot settings form (thin routes)."""

from __future__ import annotations

from typing import Any, Dict

from services.tgbot import usecases as tgbot_uc

from . import routes_base as _routes_base

Depends = _routes_base.Depends
JSONResponse = _routes_base.JSONResponse
Request = _routes_base.Request
get_admin_user = _routes_base.get_admin_user

# Expose common helpers for unit tests / backward compatible imports.
get_settings = _routes_base.get_settings
# Some tests patch this symbol from the routes module.
from core.http.clients import get_http_client  # noqa: E402

router = _routes_base.APIRouter()


@router.post("/admin/tg-bot-settings")
async def save_tg_bot_settings(request: Request, user: str = Depends(get_admin_user)):
    return await tgbot_uc.save_settings(request)


@router.get("/admin/tgbot/config.json", response_class=JSONResponse)
async def admin_tgbot_config(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    return await tgbot_uc.config_json(request)


@router.get("/admin/tgbot/info.json", response_class=JSONResponse)
async def admin_tgbot_info(request: Request, user: str = Depends(get_admin_user)) -> Dict[str, Any]:
    # Tests patch `admin.routes_tg_bot.get_http_client` and expect it to be used.
    # Fetch the client here and pass it into the usecase for deterministic behavior.
    client = await get_http_client()
    # Tests also patch `admin.routes_tg_bot.get_settings`.
    settings = get_settings()
    return await tgbot_uc.info_json(request, http_client=client, settings=settings)


__all__ = ["router", "get_settings", "get_http_client"]
